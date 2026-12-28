"""Lighter: daily Parquet files in the public AWS Open Data bucket.

https://docs.lighter.xyz/developers/integration-guides/historical-data, read on
28 December 2026. No account and no cost. One file holds every market of a day,
so it is downloaded once and each market's dataset names the same file. S3 gives
each file's SHA-256, and it is checked.

The trade file names no symbol, only ``market_id``, and its prices and sizes are
whole numbers. Lighter's market list gives both the names and the decimals.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

import httpx

from forge.shared.errors import FinThesisError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan, Web

BUCKET = "https://aws-public-blockchain.s3.us-east-2.amazonaws.com"
# The market list. The two places have separate names and numbers.
APIS = {
    "core": "https://mainnet.zklighter.elliot.ai/api/v1/orderBooks",
    "robinhood": "https://api.rh.lighter.xyz/api/v1/orderBooks",
}
# The data here, its folder and its file in the bucket.
_FILES = {"trades": ("trades", "trades.parquet"), "open-interest": ("open_interest_hourly", "oi.parquet")}
PACE = 4.0
_S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"
TERMS = (
    "Lighter's public dataset on AWS Open Data. For your own research only. Lighter's services "
    "are not offered in some countries: https://lighter.xyz/terms"
)
_SHARED = "Each file holds every market for one day, so it is much larger than one market."

INFO = SourceInfo(
    id="lighter",
    name="Lighter",
    about="Free daily files of every trade and hourly open interest, from a public AWS bucket.",
    terms=(
        "Use it for your own research. Lighter's terms say its services are not for people in "
        "the US, Canada, the UK, China, North Korea, Russia, Ukraine, Cuba, Iran, Venezuela, "
        "Sudan, Belarus, Myanmar, Syria or Turkey. Check that they allow you."
    ),
    terms_url="https://lighter.xyz/terms",
    docs_url="https://docs.lighter.xyz/developers/integration-guides/historical-data",
    data=[
        SourceChoice(id="trades", name="Trades", about="Every trade of every market."),
        SourceChoice(
            id="open-interest",
            name="Open interest and mark price",
            about="One reading at the end of each hour, for each perpetual.",
        ),
    ],
    venues=[
        SourceChoice(id="core", name="Lighter", since="2025-01-17"),
        SourceChoice(
            id="robinhood",
            name="Lighter on Robinhood Chain",
            since="2026-06-26",
            note="A separate place, with its own markets and names.",
        ),
    ],
    notes=[
        f"{_SHARED} It is downloaded once, however many markets you choose.",
        "Lighter does not document the columns of the trade file. They are kept as they are.",
        "The free files are on Amazon's public data registry and need no account.",
    ],
)


def venue(id: str) -> SourceChoice:
    found = next((v for v in INFO.venues if v.id == id), None)
    if not found:
        raise FinThesisError("Choose where on Lighter.")
    return found


def _step(decimals: object) -> str:
    return format(Decimal(1).scaleb(-int(str(decimals))), "f")


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    venue(exchange)
    async with Web(ctx, INFO.name, PACE) as web:
        response = await web.get(APIS[exchange])
    try:
        found: list[SourceMarket] = []
        for book in json.loads(response.content)["order_books"]:
            kind = {"perp": "perpetual", "spot": "spot"}.get(book["market_type"])
            # Open interest is only for perpetuals.
            if kind is None or (data == "open-interest" and kind != "perpetual"):
                continue
            symbol = str(book["symbol"])
            base_, _, quote = symbol.partition("/")
            found.append(
                SourceMarket(
                    symbol=symbol,
                    label=symbol,
                    type=kind,
                    base=base_,
                    quote=quote or None,
                    number=int(book["market_id"]),
                    price_step=_step(book["supported_price_decimals"]),
                    size_step=_step(book["supported_size_decimals"]),
                )
            )
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("Lighter's market list could not be read.") from None
    return found


def _prefix(exchange: str, data: str) -> str:
    return f"v1.1/lighter/{exchange}/mainnet/{_FILES[data][0]}/"


async def _listing(
    web: Web, exchange: str, data: str, first: date, last: date
) -> dict[date, tuple[str, int, str]]:
    """Each published day in the range: its key, size and ETag."""
    prefix = _prefix(exchange, data)
    params = {
        "list-type": "2",
        "prefix": prefix,
        "start-after": f"{prefix}date={first - timedelta(days=1)}/~",
    }
    found: dict[date, tuple[str, int, str]] = {}
    while True:
        response = await web.get(f"{BUCKET}/", params=params, limit=4 * 1024**2)
        try:
            root = ElementTree.fromstring(response.content)
            if root.tag != f"{_S3}ListBucketResult":
                raise ValueError
            past = False
            for item in root.findall(f"{_S3}Contents"):
                key = item.findtext(f"{_S3}Key", "")
                rest = key.removeprefix(prefix)
                if not rest.startswith("date=") or not rest.endswith("/" + _FILES[data][1]):
                    continue
                day = date.fromisoformat(rest[5:15])
                past = past or day > last
                if first <= day <= last:
                    size = int(item.findtext(f"{_S3}Size", ""))
                    found[day] = (key, size, item.findtext(f"{_S3}ETag", "").strip('"'))
            token = root.findtext(f"{_S3}NextContinuationToken")
        except (ElementTree.ParseError, ValueError):
            raise FinThesisError("The bucket's list of files could not be read.") from None
        if past or not token:
            return found
        params = {**params, "continuation-token": token}


class _Days:
    """The day files on this computer, shared by every market."""

    def __init__(self, ctx: Context, exchange: str, data: str) -> None:
        self.folder = ctx.downloads / "lighter" / "_days" / exchange / data
        self.index = self.folder / "index.json"
        try:
            self.known: dict[str, dict[str, str]] = json.loads(self.index.read_text())
        except (OSError, ValueError):
            self.known = {}

    def have(self, day: date) -> Path | None:
        found = self.known.get(day.isoformat())
        path = self.folder / found["file"] if found else None
        return path if path and path.is_file() else None

    def etag(self, day: date) -> str:
        return self.known.get(day.isoformat(), {}).get("etag", "")

    def remember(self, day: date, path: Path, etag: str, checked: bool) -> None:
        self.known[day.isoformat()] = {
            "file": path.name,
            "etag": etag,
            "checked": "yes" if checked else "",
        }
        base.write_atomic(self.index, json.dumps(self.known, sort_keys=True).encode())

    def checked(self, day: date) -> bool:
        return bool(self.known.get(day.isoformat(), {}).get("checked"))


def _within(exchange: str, first: date, last: date) -> tuple[date, date, list[str]]:
    since = date.fromisoformat(venue(exchange).since)
    notes: list[str] = []
    if first < since:
        notes.append(f"{venue(exchange).name} starts on {since:%-d %b %Y}.")
        first = since
    if last < first:
        raise FinThesisError(" ".join(notes) + " Choose other days.")
    return first, last, notes


def _here(ctx: Context, name: str) -> set[date]:
    return {
        date.fromisoformat(str(f["key"]))
        for f in engine.held_files(ctx.data, name)
        if f.get("key")
    }


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    first, last = base.over(ctx, first, last)
    exchange = targets[0].venue
    first, last, notes = _within(exchange, first, last)
    days = _Days(ctx, exchange, data)
    held = [_here(ctx, t.dataset(data)) for t in targets]
    wanted = base.days(first, last)
    nothing = base.Nothing(ctx, f"lighter/{exchange}/{data}")
    ask = [
        d
        for d in wanted
        if ctx.refresh
        or (not days.have(d) and d.isoformat() not in nothing)
    ]
    listed: dict[date, tuple[str, int, str]] = {}
    if ask:
        async with Web(ctx, INFO.name, PACE) as web:
            listed = await _listing(web, exchange, data, ask[0], ask[-1])
    fetch = [d for d in ask if d in listed and not (days.have(d) and days.etag(d) == listed[d][2])]
    if absent := [d for d in ask if d not in listed]:
        notes.append(f"{engine.said(absent)}: Lighter has published no file.")
    if shared := [d for d in wanted if d not in fetch and days.have(d) and any(d not in h for h in held)]:
        notes.append(f"{len(shared)} day files are already here from another market.")
    notes.append(_SHARED)
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=len(fetch),
        bytes=sum(listed[d][1] for d in fetch) if fetch else None,
        days_here=sum(all(d in h for h in held) for d in wanted),
        days_wanted=len(wanted),
        notes=notes,
    )


def _checksum(headers: httpx.Headers) -> str | None:
    """The whole file's SHA-256 as S3 keeps it; a multipart one says nothing about the whole."""
    if headers.get("x-amz-checksum-type", "FULL_OBJECT") != "FULL_OBJECT":
        return None
    said = headers.get("x-amz-checksum-sha256")
    return base64.b64decode(said).hex() if said else None


async def _fetch(
    ctx: Context,
    web: Web,
    days: _Days,
    day: date,
    key: str,
    size: int,
    etag: str,
) -> None:
    days.folder.mkdir(parents=True, exist_ok=True)
    partial = days.folder / f".{uuid.uuid4().hex}.part"
    try:
        arrived = await web.download(
            f"{BUCKET}/{key}", partial, headers={"x-amz-checksum-mode": "ENABLED"}
        )
        theirs = _checksum(arrived.headers)
        if theirs and theirs != arrived.sha256:
            raise FinThesisError("It does not match the source's checksum.")
        if arrived.bytes != size:
            raise FinThesisError("It is not the size the bucket lists.")
        with partial.open("rb") as handle:
            start = handle.read(4)
            handle.seek(-4, 2)
            if start != b"PAR1" or handle.read(4) != b"PAR1":
                raise FinThesisError("It is not a whole Parquet file.")
        path = base.place(partial, days.folder / f"{day}.parquet", arrived.sha256)
        days.remember(day, path, etag, theirs is not None)
    finally:
        partial.unlink(missing_ok=True)


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    progress = ctx.progress
    first, last = base.over(ctx, first, last)
    exchange = target.venue
    first, last, notes = _within(exchange, first, last)
    name = target.dataset(data)
    progress.dataset = name
    days = _Days(ctx, exchange, data)
    held = _here(ctx, name)
    nothing = base.Nothing(ctx, f"lighter/{exchange}/{data}")
    wanted = base.days(first, last)
    missing = [d for d in wanted if ctx.refresh or d not in held]
    progress.days, progress.days_wanted = len(wanted) - len(missing), len(wanted)
    if not missing:
        progress.message = " ".join(["You already have this.", *notes])
        return
    ask = [d for d in missing if ctx.refresh or (not days.have(d) and d.isoformat() not in nothing)]
    base.ignored(ctx, "lighter")
    added: list[dict[str, object]] = []
    failed: list[str] = []
    unreachable = 0
    absent: list[date] = []
    try:
        async with Web(ctx, INFO.name, PACE) as web:
            listed = await _listing(web, exchange, data, ask[0], ask[-1]) if ask else {}
            fetch = [
                d
                for d in ask
                if d in listed and not (days.have(d) and days.etag(d) == listed[d][2])
            ]
            progress.files = len(fetch)
            base.ask_first(ctx, sum(listed[d][1] for d in fetch))
            for day in missing:
                ctx.check()
                progress.message = f"{target.symbol} {day}"
                if day in fetch:
                    try:
                        await _fetch(ctx, web, days, day, *listed[day])
                        unreachable = 0
                        progress.done += 1
                    except (httpx.HTTPError, OSError, FinThesisError) as error:
                        failed.append(f"{day}: {engine.why(error)}")
                        unreachable += isinstance(error, httpx.HTTPError)
                        if isinstance(error, OSError) or unreachable >= 3:
                            break
                        continue
                path = days.have(day)
                if path is None:
                    absent.append(day)
                    # A new day's file can still be on its way.
                    if day < ctx.now() - timedelta(days=3):
                        nothing.add(ctx, day.isoformat())
                    continue
                nothing.forget(day.isoformat())
                sha = base.fingerprint(path)
                added.append(
                    base.entry(
                        path,
                        day.isoformat(),
                        base.start_of(day),
                        base.end_of(day),
                        f"{BUCKET}/{_prefix(exchange, data)}date={day}/{_FILES[data][1]}",
                        source_checksum=f"sha256:{sha}" if days.checked(day) else None,
                        source_etag=days.etag(day),
                    )
                )
    finally:
        base.keep_files(
            ctx,
            target,
            data,
            name,
            added,
            terms=TERMS,
            holds="Every market of the day. market_id or symbol picks one.",
        )
        nothing.save()
    if failed:
        got = len(added)
        raise base.missed(failed, len(missing) - got - len(absent), len(missing))
    progress.days = len(wanted) - len(absent)
    if absent:
        notes.append(f"{engine.said(absent)}: Lighter has published no file.")
    progress.message = " ".join([f"{progress.days} of {len(wanted)} days.", *notes])
