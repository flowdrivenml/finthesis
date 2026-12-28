"""Alpaca bars for Get data: the answers exactly as sent, and ``bars`` beside them.

Only days that are not here yet are asked for. Prices adjusted for splits change
when a company splits again, so those are asked for whole each time and never
mixed with an earlier answer.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx

from forge.datastore.formats import arrow, schema
from forge.datastore.store import MANIFEST, Store
from forge.historical.archives.storage.files import publish
from forge.instruments import alpaca
from forge.instruments.values import array, obj
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client

from . import engine
from .targets import DataTarget

TERMS = "Alpaca market data. For your own research only. Do not share or publish this data."
_DATA = re.compile(
    r"bars-(?P<interval>1m|5m|15m|1h|4h|1d)"
    r"(?P<split>-split-\d{4}-\d\d-\d\d-\d{4}-\d\d-\d\d)?"
)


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


async def _answers(
    http: HttpClient,
    key: alpaca.Key,
    target: DataTarget,
    params: dict[str, str],
    check: Callable[[], None],
    progress: engine.Progress,
) -> list[tuple[bytes, list[dict[str, object]]]]:
    """Every page of one request, with its bars."""
    pages: list[tuple[bytes, list[dict[str, object]]]] = []
    while True:
        check()
        content, answer = await alpaca.get(http, alpaca.BARS, key, params)
        progress.bytes += len(content)
        found = obj(obj(answer).get("bars")).get(target.symbol)
        pages.append((content, [obj(item) for item in array(found or [])]))
        token = obj(answer).get("next_page_token")
        if not token:
            return pages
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
) -> None:
    """Get the missing days of one symbol. A chunk is added only when complete."""
    asked = _DATA.fullmatch(wanted)
    if not asked:
        raise FinThesisError("Alpaca has no such data.")
    if key is None:
        raise FinThesisError("Add your Alpaca key under Sources and keys first.")
    interval, split = asked["interval"], bool(asked["split"])
    moment = now or datetime.now(UTC)
    # The free plan refuses the last 15 minutes, so a day counts once it is older.
    over = (moment - alpaca.DELAY).date() - timedelta(days=1)
    first, last = max(first, alpaca.FIRST_DAY), min(last, over)
    if last < first:
        raise FinThesisError("Alpaca's bars start in 2016, and only finished days are offered.")
    name = target.dataset(wanted)
    progress.dataset = name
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
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    have = engine.covered(spans, first, last)
    progress.days, progress.days_wanted = len(have), len(every)
    chunks = _chunks(
        [day for day in every if day not in have], 31 if interval in ("1m", "5m") else 366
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
    _ignored(downloads / "canonical" / "alpaca")
    into, tables = downloads / name, downloads / "canonical" / name
    into.mkdir(parents=True, exist_ok=True)
    tables.mkdir(parents=True, exist_ok=True)
    market = target.market()
    bars_total = 0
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
                "timeframe": alpaca.TIMEFRAMES[interval],
                "start": f"{start}T00:00:00Z",
                "end": f"{end}T23:59:59Z",
                "limit": "10000",
                "adjustment": "split" if split else "raw",
                # The whole market. Never changed to the one small exchange by itself.
                "feed": "sip",
                "sort": "asc",
            }
            pages = await _answers(http, key, target, params, check, progress)
            bars = [bar for _, found in pages for bar in found]
            progress.done += 1
            if not bars:
                if not split:
                    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
                    engine.remember_nothing(data, name, days, moment.date())
                continue
            # Where each page begins, so that together they cover the whole chunk.
            begins = [open_ns]
            for _, found in pages[1:]:
                begins.append(_ns(str(found[0]["t"])) if found else begins[-1])
            ends = [begin - 1 for begin in begins[1:]] + [close_ns]
            files: list[dict[str, object]] = []
            made: list[Path] = []
            try:
                for number, (content, _) in enumerate(pages):
                    label = f"{start}_{end}-p{number + 1:05}"
                    path, new = _keep_as_sent(into, label, content)
                    if new:
                        made.append(path)
                    files.append(
                        _file(path, key=label, start_time=begins[number], end_time=ends[number])
                    )
                digest = hashlib.sha256(b"".join(content for content, _ in pages)).hexdigest()
                table = tables / f"{start}_{end}.{digest[:8]}.parquet"
                if not table.is_file():
                    partial = tables / f".{uuid.uuid4().hex}.part"
                    _table(partial, str(market["id"]), interval, bars)
                    publish(partial, table)
                    partial.unlink(missing_ok=True)
            except BaseException:
                # Made just now and in no dataset yet.
                for path in made:
                    path.unlink(missing_ok=True)
                raise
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
            _add_table(data, downloads, name, market, keep, _file(table, key=f"{start}_{end}"))
            bars_total += len(bars)
    if not bars_total:
        raise FinThesisError("Alpaca has no bars for these days. The market may have been closed.")
    progress.message = f"{bars_total:,} bars."
