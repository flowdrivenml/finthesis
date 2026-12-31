"""Alpaca for Get data: the answers exactly as sent, and ``bars`` beside the bars.

Trades and quotes can be millions of rows a day. Each page is written as it
arrives and none is held in memory. All are the whole market (``sip``), never the
one small exchange. Splits and dividends of the symbol are kept beside them.

Only days that are not here yet are asked for. Prices adjusted for splits change
when a company splits again, so those are asked for whole each time and never
mixed with an earlier answer.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx

from forge.archives.files import publish
from forge.datastore.formats import arrow, schema
from forge.datastore.store import MANIFEST, Store
from forge.instruments import alpaca
from forge.instruments.values import array, obj
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client

from . import engine
from .standard import Converts
from .targets import DataTarget

TERMS = "Alpaca market data. For your own research only. Do not share or publish this data."
# What ``convert`` below makes. Its tests use invented answers, because a real one needs
# somebody's own key: ``confirmed`` gets a day after it was checked with a real answer.
CONVERTS = [
    Converts(
        source="alpaca",
        data="bars",
        format="bars",
        markets=["stock"],
        event_time=True,
        receive_time=False,
        size=1.0,
        confirmed="",
    )
]
_DATA = re.compile(
    r"bars-(?P<interval>1m|5m|15m|1h|4h|1d)"
    r"(?P<split>-split-\d{4}-\d\d-\d\d-\d{4}-\d\d-\d\d)?"
    r"|(?P<ticks>trades|quotes)"
)
_URLS = {"bars": alpaca.BARS, "trades": alpaca.TRADES, "quotes": alpaca.QUOTES}
# The most rows one answer holds, and the requests the free plan allows in a minute.
PAGE = 10_000
PER_MINUTE = int(alpaca.PER_SECOND * 60)
# A trade as Alpaca writes it takes about this many bytes.
_TRADE_BYTES = 110


def _ns(stamp: str) -> int:
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return int(moment.timestamp()) * 1_000_000_000 + moment.microsecond * 1000


def _chunks(days: list[date], longest: int) -> list[tuple[date, date]]:
    """Runs of neighbouring days, none longer than one request run should be."""
    found: list[tuple[date, date]] = []
    for day in days:
        if (
            found
            and day - found[-1][1] == timedelta(days=1)
            and (day - found[-1][0]).days < longest
        ):
            found[-1] = (found[-1][0], day)
        else:
            found.append((day, day))
    return found


def _ignored(folder: Path) -> None:
    """Git, if the data folder is ever inside a repository, leaves these alone."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".gitignore").write_text("*\n")


def _file(path: Path, **more: object) -> dict[str, object]:
    content = path.read_bytes()
    return {
        "path": str(path),
        "fingerprint": f"sha256:{hashlib.sha256(content).hexdigest()}",
        "bytes": len(content),
        "url": alpaca.BARS,
        **more,
    }


def _keep_as_sent(folder: Path, name: str, content: bytes) -> tuple[Path, bool]:
    """The answer, byte for byte, under a name that says what is in it."""
    path = folder / f"{name}.{hashlib.sha256(content).hexdigest()[:8]}.json"
    if path.is_file() and path.read_bytes() == content:
        return path, False
    partial = folder / f".{uuid.uuid4().hex}.part"
    try:
        partial.write_bytes(content)
        publish(partial, path)
    finally:
        partial.unlink(missing_ok=True)
    return path, True


async def _pages(
    http: HttpClient,
    key: alpaca.Key,
    target: DataTarget,
    family: str,
    params: dict[str, str],
    check: Callable[[], None],
    progress: engine.Progress,
) -> AsyncIterator[tuple[bytes, list[dict[str, object]]]]:
    """One page after another of one request, each with its rows."""
    while True:
        check()
        content, answer = await alpaca.get(http, _URLS[family], key, params)
        progress.bytes += len(content)
        found = obj(obj(answer).get(family)).get(target.symbol)
        yield content, [obj(item) for item in array(found or [])]
        token = obj(answer).get("next_page_token")
        if not token:
            return
        params = {**params, "page_token": str(token)}


async def _actions(
    http: HttpClient,
    key: alpaca.Key,
    target: DataTarget,
    into: Path,
    today: date,
    check: Callable[[], None],
) -> list[dict[str, object]]:
    """Splits and dividends since the first day of the data, so that a jump in the
    prices has its reason beside it."""
    params = {
        "symbols": target.symbol,
        "types": "forward_split,reverse_split,cash_dividend,stock_dividend",
        "start": str(alpaca.FIRST_DAY),
        "end": str(today),
        "limit": "1000",
    }
    files: list[dict[str, object]] = []
    while True:
        check()
        content, answer = await alpaca.get(http, alpaca.ACTIONS, key, params)
        label = f"actions_{len(files) + 1}"
        path, _ = _keep_as_sent(into, label, content)
        files.append(_file(path, key=label, url=alpaca.ACTIONS))
        token = obj(answer).get("next_page_token")
        if not token:
            return files
        params = {**params, "page_token": str(token)}


def _table(path: Path, market: str, interval: str, bars: list[dict[str, object]]) -> None:
    pa, parquet = arrow(), arrow("parquet")
    shape = schema("bars", "alpaca")
    columns = {
        "market": [market] * len(bars),
        "event_time": [_ns(str(bar["t"])) for bar in bars],
        "receive_time": [None] * len(bars),
        "interval": [interval] * len(bars),
        **{
            column: [Decimal(str(bar[short])) for bar in bars]
            for column, short in zip(
                ("open", "high", "low", "close", "volume"), "ohlcv", strict=True
            )
        },
        "volume_unit": ["shares"] * len(bars),
        "trade_count": [bar.get("n") for bar in bars],
    }
    parquet.write_table(pa.table(columns, schema=shape), path, compression="zstd")


def _write_table(
    tables: Path,
    chunk: str,
    contents: list[bytes],
    market: str,
    interval: str,
    bars: list[dict[str, object]],
) -> Path:
    """The table of some answers; its name says which days and which answers."""
    digest = hashlib.sha256(b"".join(contents)).hexdigest()
    table = tables / f"{chunk}.{digest[:8]}.parquet"
    if not table.is_file():
        partial = tables / f".{uuid.uuid4().hex}.part"
        _table(partial, market, interval, bars)
        publish(partial, table)
        partial.unlink(missing_ok=True)
    return table


def _add_table(
    data: Store,
    downloads: Path,
    name: str,
    market: dict[str, object],
    keep: bool,
    file: dict[str, object],
) -> None:
    raw = data.load(name, "raw")
    staging = downloads / ".adding" / uuid.uuid4().hex
    staging.mkdir(parents=True)
    manifest = {
        "finthesis": 1,
        "kind": "canonical",
        "keep": keep,
        "name": name,
        "type": "bars",
        "format": "bars v1",
        "source": "alpaca",
        "terms": TERMS,
        "markets": [market],
        "versions": [
            {
                "version": 1,
                "created_at": datetime.now(UTC).isoformat(),
                "adapter": "alpaca-bars 1",
                "made_from": [{"name": name, "version": raw.latest.version}],
                "files": [file],
            }
        ],
    }
    try:
        (staging / MANIFEST).write_text(json.dumps(manifest, indent=2))
        data.add(staging)
    finally:
        (staging / MANIFEST).unlink(missing_ok=True)
        staging.rmdir()


def convert(
    data: Store,
    data_root: Path,
    name: str,
    folder: str = engine.FOLDER,
    stopped: Callable[[], bool] = lambda: False,
    shown: Callable[[int, int], None] = lambda done, total: None,
) -> int:
    """Make ``bars`` again from the answers that are here. Asks nobody.

    Returns how many tables were made. An answer whose table exists is skipped.
    """
    raw = data.load(name, "raw")
    asked = _DATA.fullmatch(name.rsplit("/", 1)[-1])
    if raw.source != "alpaca" or not asked or not raw.markets:
        raise FinThesisError("There is no converter for this data.")
    done: set[str] = set()
    keep = (raw.model_extra or {}).get("keep") is not False
    if (data.folder("canonical", name) / MANIFEST).is_file():
        made = data.load(name, "canonical")
        done = {str((f.model_extra or {}).get("key")) for f in made.latest.files}
    pages: dict[str, list[tuple[str, Path]]] = {}
    for file in raw.latest.files:
        label = str((file.model_extra or {}).get("key") or "")
        chunk, page, _ = label.partition("-p")
        if page and chunk not in done:
            pages.setdefault(chunk, []).append((label, data.location(raw, file)))
    downloads = data_root / folder
    _ignored(downloads / "canonical" / "alpaca")
    tables = downloads / "canonical" / name
    tables.mkdir(parents=True, exist_ok=True)
    market = raw.markets[0].model_dump(exclude_none=True)
    total = 0
    for number, (chunk, found) in enumerate(sorted(pages.items())):
        shown(number, len(pages))
        if stopped():
            raise engine.Stopped
        contents = [path.read_bytes() for _, path in sorted(found)]
        bars = [
            obj(bar)
            for content in contents
            for some in obj(obj(json.loads(content)).get("bars")).values()
            for bar in array(some or [])
        ]
        if not bars:
            continue
        table = _write_table(tables, chunk, contents, str(market["id"]), asked["interval"], bars)
        _add_table(data, downloads, name, market, keep, _file(table, key=chunk))
        total += 1
    return total


async def counts(
    target: DataTarget,
    first: date,
    last: date,
    *,
    key: alpaca.Key | None,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stopped: Callable[[], bool] = lambda: False,
    now: datetime | None = None,
) -> dict[date, int]:
    """The days with trading and the trades on each, asked for as one bar a day.
    Nothing is saved."""
    if key is None:
        raise FinThesisError("Add your Alpaca key under Sources and keys first.")
    over = ((now or datetime.now(UTC)) - alpaca.DELAY).date() - timedelta(days=1)
    last = min(last, over)
    if last < first:
        return {}

    def check() -> None:
        if stopped():
            raise engine.Stopped

    settings = settings or HttpSettings()
    async with open_configured_http_client(
        settings,
        requests_per_second=min(settings.requests_per_second, alpaca.PER_SECOND),
        transport=transport,
    ) as http:
        params = {
            "symbols": target.symbol,
            "timeframe": alpaca.TIMEFRAMES["1d"],
            "start": f"{first}T00:00:00Z",
            "end": f"{last}T23:59:59Z",
            "limit": "10000",
            "adjustment": "raw",
            "feed": "sip",
            "sort": "asc",
        }
        pages = _pages(http, key, target, "bars", params, check, engine.Progress())
        return {
            date.fromisoformat(str(bar["t"])[:10]): int(str(bar.get("n") or 0))
            async for _, found in pages
            for bar in found
        }


async def look(
    target: DataTarget,
    first: date,
    last: date,
    *,
    key: alpaca.Key | None,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stopped: Callable[[], bool] = lambda: False,
    now: datetime | None = None,
) -> list[date]:
    """The days with trading."""
    found = await counts(
        target, first, last, key=key, settings=settings, transport=transport,
        stopped=stopped, now=now,
    )  # fmt: skip
    return sorted(found)


def newer(data: str, found: dict[date, int]) -> engine.Newer:
    """What a download of these days would be. Alpaca does not say sizes: for
    trades they follow from the number of trades, for quotes from nothing."""
    days = sorted(found)
    if data.startswith("bars") or not days:
        return engine.Newer(days, None if days else 0)
    trades = sum(found.values())
    requests = sum(-(-count // PAGE) or 1 for count in found.values())
    minutes = max(1, -(-requests // PER_MINUTE))
    if data == "quotes":
        said = (
            f"Quotes are usually many times more than the {trades:,} trades of these days: "
            f"well over {minutes} minutes at Alpaca's limit. Try one day first."
        )
        return engine.Newer(days, None, said=said)
    said = f"About {trades:,} trades, about {minutes} minutes at Alpaca's limit."
    return engine.Newer(days, trades * _TRADE_BYTES, exact=False, files=requests, said=said)


async def run(
    target: DataTarget,
    wanted: str,
    first: date,
    last: date,
    data: Store,
    data_root: Path,
    progress: engine.Progress,
    *,
    key: alpaca.Key | None,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stopped: Callable[[], bool] = lambda: False,
    now: datetime | None = None,
    folder: str = engine.FOLDER,
    keep: bool = True,
    only: list[tuple[date, date]] | None = None,
    one_day: bool = False,
) -> None:
    """Get the missing days of one symbol. A chunk is added only when complete.

    With ``one_day``, the newest day with trading in the week before ``last``.
    """
    asked = _DATA.fullmatch(wanted)
    if not asked:
        raise FinThesisError("Alpaca has no such data.")
    if key is None:
        raise FinThesisError("Add your Alpaca key under Sources and keys first.")
    interval, split = asked["interval"], bool(asked["split"])
    family = asked["ticks"] or "bars"
    moment = now or datetime.now(UTC)
    # The free plan refuses the last 15 minutes, so a day counts once it is older.
    over = (moment - alpaca.DELAY).date() - timedelta(days=1)
    first, last = max(first, alpaca.FIRST_DAY), min(last, over)
    if last < first:
        raise FinThesisError("Alpaca's bars start in 2016, and only finished days are offered.")
    name = target.dataset(wanted)
    progress.dataset = name
    if one_day:
        week = max(first, last - timedelta(days=6))
        open_days = await look(
            target, week, last, key=key, settings=settings, transport=transport,
            stopped=stopped, now=now,
        )  # fmt: skip
        if not open_days:
            raise FinThesisError("Alpaca has no bars in the last week of these dates.")
        first = last = open_days[-1]
    held = engine.held_files(data, name)
    spans = (
        []
        if split
        else [
            (int(str(f["start_time"])), int(str(f["end_time"])))
            for f in held
            if f.get("start_time") is not None and f.get("end_time") is not None
        ]
    )
    every = engine.days_between(first, last, only)
    have = [day for day in engine.covered(spans, first, last) if day in set(every)]
    progress.days, progress.days_wanted = len(have), len(every)
    chunks = _chunks(
        [day for day in every if day not in have],
        # Trades and quotes are added a day at a time, so a stop loses one day at most.
        1 if family != "bars" else 31 if interval in ("1m", "5m") else 366,
    )
    if not chunks:
        progress.message = "You already have this."
        return
    progress.files = len(chunks)

    def check() -> None:
        if stopped():
            raise engine.Stopped

    downloads = data_root / folder
    _ignored(downloads / "alpaca")
    into, tables = downloads / name, downloads / "canonical" / name
    into.mkdir(parents=True, exist_ok=True)
    if family == "bars":
        _ignored(downloads / "canonical" / "alpaca")
        tables.mkdir(parents=True, exist_ok=True)
    market = target.market()
    total, unread = 0, ""

    def add(files: list[dict[str, object]]) -> None:
        engine.add_raw(
            data,
            downloads,
            target,
            wanted,
            name,
            files,
            keep,
            terms=TERMS,
            format="json",
            adjustment="split" if split else "raw",
            feed="sip",
        )

    settings = settings or HttpSettings()
    async with open_configured_http_client(
        settings,
        requests_per_second=min(settings.requests_per_second, alpaca.PER_SECOND),
        transport=transport,
    ) as http:
        for start, end in chunks:
            progress.message = f"{target.symbol} {start} to {end}"
            open_ns = engine.nanoseconds(engine.moment(start))
            close_ns = engine.nanoseconds(engine.moment(end + timedelta(days=1))) - 1
            params = {
                "symbols": target.symbol,
                "start": f"{start}T00:00:00Z",
                "end": f"{end}T23:59:59.999999999Z",
                "limit": str(PAGE),
                # The whole market. Never changed to the one small exchange by itself.
                "feed": "sip",
                "sort": "asc",
            }
            if family == "bars":
                params["timeframe"] = alpaca.TIMEFRAMES[interval]
                params["adjustment"] = "split" if split else "raw"
            files: list[dict[str, object]] = []
            made: list[Path] = []
            bars: list[dict[str, object]] = []
            contents: list[bytes] = []
            rows = 0
            table: Path | None = None
            try:
                async for content, found in _pages(
                    http, key, target, family, params, check, progress
                ):
                    if not found:
                        continue
                    if shutil.disk_usage(into).free < engine.KEEP_FREE + len(content):
                        raise FinThesisError("There is not enough free disk space.")
                    label = f"{start}_{end}-p{len(files) + 1:05}"
                    path, new = _keep_as_sent(into, label, content)
                    if new:
                        made.append(path)
                    # Each page's span ends where the next begins, so that together
                    # they cover the whole chunk.
                    begins = _ns(str(found[0]["t"])) if files else open_ns
                    if files:
                        files[-1]["end_time"] = max(int(str(files[-1]["start_time"])), begins - 1)
                    files.append(
                        _file(
                            path,
                            key=label,
                            url=_URLS[family],
                            start_time=begins,
                            end_time=close_ns,
                        )
                    )
                    rows += len(found)
                    if family == "bars":
                        bars += found
                        contents.append(content)
                    else:
                        progress.message = f"{target.symbol} {start}: {rows:,} {family}"
                if rows and family == "bars":
                    table = _write_table(
                        tables, f"{start}_{end}", contents, str(market["id"]), interval, bars
                    )
            except BaseException:
                # Made just now and in no dataset yet.
                for path in made:
                    path.unlink(missing_ok=True)
                raise
            progress.done += 1
            if not rows:
                if not split:
                    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
                    engine.remember_nothing(data, name, days, moment.date())
                continue
            add(files)
            if table:
                _add_table(data, downloads, name, market, keep, _file(table, key=f"{start}_{end}"))
            total += rows
        if total:
            try:
                add(await _actions(http, key, target, into, moment.date(), check))
            except FinThesisError as error:
                unread = f" Splits and dividends could not be read: {error}"
    if not total:
        raise FinThesisError(
            f"Alpaca has no {family} for these days. The market may have been closed."
        )
    progress.message = f"{total:,} {family}.{unread}"
