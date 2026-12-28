"""US stock and ETF bars from Alpaca, with the person's own key. Read only.

Only two addresses are ever called: the list of assets on the paper-trading
host, and historical bars. The key travels in the request headers to those two
and nowhere else; it is never part of a message, a file or a dataset.

Do not release this before Alpaca has had the 30 days' written notice its terms
ask for.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from forge.datastore.formats import arrow, schema
from forge.datastore.store import Store
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client

from . import store
from .values import array, obj

ASSETS = "https://paper-api.alpaca.markets/v2/assets"
BARS = "https://data.alpaca.markets/v2/stocks/bars"
_ALLOWED = frozenset({ASSETS, BARS})
FIRST_DAY = date(2016, 1, 1)
# The free plan refuses the last 15 minutes.
_DELAY = timedelta(minutes=16)
# 200 requests a minute are allowed; this stays under it.
_PER_SECOND = 3.0
_LIMIT = 40 * 1024 * 1024
TIMEFRAMES = {"1m": "1Min", "1h": "1Hour", "1d": "1Day"}
type Interval = Literal["1m", "1h", "1d"]
type Adjustment = Literal["raw", "split"]


@dataclass(frozen=True)
class Key:
    id: str = field(repr=False)
    secret: str = field(repr=False)

    def headers(self) -> dict[str, str]:
        return {"APCA-API-KEY-ID": self.id, "APCA-API-SECRET-KEY": self.secret}


def symbol_of(listed: str) -> str:
    """Class shares are BRK-B in the list and BRK.B at Alpaca."""
    return listed.replace("-", ".")


def assets_file(data_root: Path) -> Path:
    return store.folder(data_root) / "lists" / "alpaca-assets.json"


def assets(data_root: Path) -> frozenset[str]:
    """The symbols Alpaca has, as last read. Empty before a key was saved."""
    try:
        return frozenset(json.loads(assets_file(data_root).read_text()))
    except (OSError, ValueError):
        return frozenset()


async def _get(
    http: HttpClient, url: str, key: Key, params: Mapping[str, str]
) -> tuple[bytes, Any]:
    if url not in _ALLOWED or urlsplit(url).scheme != "https":
        raise FinThesisError("That address is not one Studio may call.")
    try:
        response = await http.get(
            url, params=params, headers=key.headers(), max_response_bytes=_LIMIT
        )
    except httpx.HTTPStatusError as error:
        # What Alpaca wrote back is not repeated.
        status = error.response.status_code
        if status == 401:
            message = "Alpaca did not accept the key. Use a paper-trading key and check both parts."
        elif status == 403 and url == BARS:
            message = "Your Alpaca account does not allow the full-market feed for these dates."
        elif status == 429:
            message = "Alpaca says there were too many requests. Try again in a minute."
        else:
            message = f"Alpaca answered with HTTP {status}."
        raise FinThesisError(message) from None
    except httpx.HTTPError:
        raise FinThesisError("Alpaca could not be reached. Try again.") from None
    try:
        return response.content, json.loads(response.content, parse_float=Decimal)
    except ValueError:
        raise FinThesisError("Alpaca's answer could not be read.") from None


async def fetch_assets(
    data_root: Path,
    key: Key,
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Which US stocks and ETFs Alpaca has, by symbol. Nothing else is kept."""
    async with open_configured_http_client(settings or HttpSettings(), transport=transport) as http:
        _, answer = await _get(http, ASSETS, key, {"status": "active", "asset_class": "us_equity"})
    symbols = sorted({str(obj(item)["symbol"]) for item in array(answer)})
    if not symbols:
        raise FinThesisError("Alpaca sent an empty list.")
    path = assets_file(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(symbols))
    os.replace(temporary, path)
    return len(symbols)


@dataclass(frozen=True)
class Wanted:
    symbol: str  # as Alpaca writes it
    interval: Interval
    adjustment: Adjustment
    start: date
    end: date


def _times(wanted: Wanted, now: datetime) -> tuple[str, str]:
    start = datetime.combine(max(wanted.start, FIRST_DAY), datetime.min.time(), UTC)
    last = datetime.combine(wanted.end + timedelta(days=1), datetime.min.time(), UTC)
    end = min(last - timedelta(seconds=1), now - _DELAY)
    if end <= start:
        raise FinThesisError("There are no finished bars between these dates yet.")
    return start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")


def _ns(stamp: str) -> int:
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return int(moment.timestamp()) * 1_000_000_000 + moment.microsecond * 1000


def _file(folder: Path, name: str, **extra: object) -> dict[str, object]:
    path = folder / name
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"path": name, "fingerprint": f"sha256:{digest}", "bytes": path.stat().st_size, **extra}


async def download(
    wanted: Wanted,
    key: Key,
    into: Path,
    data: Store,
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    progress: Callable[[int], None] = lambda _: None,
) -> int:
    """Download bars and add them to My data, as received and as ``bars``.

    ``into`` must not exist yet. ``progress`` hears the number of bars so far and
    may raise to stop. Nothing is added unless every page arrived.
    """
    moment = now or datetime.now(UTC)
    start, end = _times(wanted, moment)
    params = {
        "symbols": wanted.symbol,
        "timeframe": TIMEFRAMES[wanted.interval],
        "start": start,
        "end": end,
        "limit": "10000",
        "adjustment": wanted.adjustment,
        # The whole market. Never changed to the one small exchange by itself.
        "feed": "sip",
        "sort": "asc",
        # asof is left at its default, so bars from before a rename are included.
    }
    into.mkdir(parents=True)  # noqa: ASYNC240 - its own thread, nothing else to block
    try:
        return await _fetch_into(
            wanted, key, into, data, params, moment, settings, transport, progress
        )
    except BaseException:
        # Our own folder, made above. Nothing in it has been added yet.
        if not (into / "raw" / "dataset.json").exists():
            shutil.rmtree(into, ignore_errors=True)
        raise


async def _fetch_into(
    wanted: Wanted,
    key: Key,
    into: Path,
    data: Store,
    params: dict[str, str],
    moment: datetime,
    settings: HttpSettings | None,
    transport: httpx.AsyncBaseTransport | None,
    progress: Callable[[int], None],
) -> int:
    name = f"alpaca/{wanted.symbol.lower()}/bars-{wanted.interval}-{wanted.adjustment}"
    market = f"alpaca:{wanted.symbol}"
    raw, made = into / "raw", into / "canonical"
    raw.mkdir()
    made.mkdir()
    pa, parquet = arrow(), arrow("parquet")
    shape = schema("bars", "alpaca")
    rows, first, last, pages = 0, 0, 0, 0
    files: list[dict[str, object]] = []
    with parquet.ParquetWriter(made / "bars.parquet", shape, compression="zstd") as writer:
        async with open_configured_http_client(
            settings or HttpSettings(), requests_per_second=_PER_SECOND, transport=transport
        ) as http:
            while True:
                content, answer = await _get(http, BARS, key, params)
                pages += 1
                page = f"page-{pages:05}.json.gz"
                with gzip.open(raw / page, "wb") as handle:
                    handle.write(content)
                files.append(_file(raw, page, key=page))
                found = obj(obj(answer).get("bars")).get(wanted.symbol)
                bars = [obj(item) for item in array(found or [])]
                if bars:
                    times = [_ns(str(bar["t"])) for bar in bars]
                    first = first or times[0]
                    last = times[-1]
                    rows += len(bars)
                    columns = {
                        "market": [market] * len(bars),
                        "event_time": times,
                        "receive_time": [None] * len(bars),
                        "interval": [wanted.interval] * len(bars),
                        **{
                            column: [Decimal(str(bar[short])) for bar in bars]
                            for column, short in zip(
                                ("open", "high", "low", "close", "volume"), "ohlcv", strict=True
                            )
                        },
                        "volume_unit": ["shares"] * len(bars),
                        "trade_count": [bar.get("n") for bar in bars],
                    }
                    writer.write_table(pa.table(columns, schema=shape))
                progress(rows)
                token = obj(answer).get("next_page_token")
                if not token:
                    break
                params["page_token"] = str(token)
    if not rows:
        raise FinThesisError("Alpaca sent no bars for these dates.")
    created = moment.isoformat(timespec="seconds")
    described: dict[str, object] = {
        "finthesis": 1,
        "name": name,
        "type": "bars",
        "source": "alpaca",
        "terms": "Alpaca market data, for your own use under Alpaca's terms.",
        "markets": [{"id": market, "symbol": wanted.symbol, "instrument": "stock", "quote": "USD"}],
        "adjustment": wanted.adjustment,
        "feed": "sip",
    }

    def add(folder: Path, kind: str, content: dict[str, object]) -> int:
        manifest = {**described, "kind": kind, **content}
        (folder / "dataset.json").write_text(json.dumps(manifest, indent=2))
        return data.add(folder).dataset.latest.version

    number = add(
        raw,
        "raw",
        {
            "format": "json.gz",
            "versions": [{"version": 1, "created_at": created, "files": files}],
        },
    )
    bars_file = _file(made, "bars.parquet", key="bars", rows=rows, start_time=first, end_time=last)
    add(
        made,
        "canonical",
        {
            "format": "bars v1",
            "versions": [
                {
                    "version": 1,
                    "created_at": created,
                    "adapter": "alpaca-bars 1",
                    "made_from": [{"name": name, "version": number}],
                    "files": [bars_file],
                }
            ],
        },
    )
    return rows
