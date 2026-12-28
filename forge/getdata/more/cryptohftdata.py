"""CryptoHFTData: recordings of exchanges' public feeds, one Parquet file an hour.

https://www.cryptohftdata.com/docs and /terms, read on 28 December 2026. A file
is ``{exchange}/{day}/{HH}/{symbol}_{type}.parquet``. Without a key the address
allows 60 files a minute; a free key, sent only as a short-lived token, lifts that.
There is no list of checksums or sizes. The server's ETag is the file's MD5, so
each file is checked against it.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx

from forge.shared.errors import FinThesisError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan, Web

API = "https://api.cryptohftdata.com/v1"
GAPS = "https://www.cryptohftdata.com/docs/data-gaps-and-corrections"
TERMS = (
    "CryptoHFTData's recording, not the exchange's own file. Personal use, or use inside "
    "your company. Do not share, publish or resell it. https://www.cryptohftdata.com/terms"
)
# The data type here, and its word in a file name.
_FILES = {
    "liquidations": "liquidations",
    "trades": "trades",
    "order-book": "orderbook",
    "funding": "mark_price",
    "open-interest": "open_interest",
}
_SPOT_DATA = ["trades", "order-book"]
_ALL = list(_FILES)
# Requests a second. 60 a minute are allowed without a key; a key has no limit.
PACE = {"anonymous": 1.0, "keyed": 4.0}
_MD5 = re.compile(r'"?([0-9a-f]{32})"?')


def _venue(id: str, name: str, since: str, *, spot: bool = False, until: str = "") -> SourceChoice:
    return SourceChoice(
        id=id, name=name, since=since, until=until, data=_SPOT_DATA if spot else _ALL
    )


VENUES = [
    _venue("binance_futures", "Binance futures", "2025-06-28"),
    _venue("bybit", "Bybit futures", "2025-06-28"),
    _venue("okx_futures", "OKX futures", "2025-06-28"),
    _venue("bitget_futures", "Bitget futures", "2025-07-15"),
    _venue("kraken_derivatives", "Kraken futures", "2025-06-28"),
    _venue("hyperliquid_futures", "Hyperliquid futures", "2025-09-29"),
    _venue("lighter", "Lighter", "2025-12-30"),
    _venue("aster_futures", "Aster futures", "2025-09-29"),
    _venue("bitmex", "BitMEX futures (closed)", "2025-09-29", until="2026-09-22"),
    _venue("binance_spot", "Binance spot", "2025-06-28", spot=True),
    _venue("bybit_spot", "Bybit spot", "2025-06-28", spot=True),
    _venue("okx_spot", "OKX spot", "2025-06-28", spot=True),
    _venue("bitget_spot", "Bitget spot", "2025-07-15", spot=True),
    _venue("kraken_spot", "Kraken spot", "2025-06-28", spot=True),
    _venue("hyperliquid_spot", "Hyperliquid spot", "2025-09-29", spot=True),
]

INFO = SourceInfo(
    id="cryptohftdata",
    name="CryptoHFTData",
    about="Free recordings of nine exchanges' public feeds, one file for each hour.",
    terms=(
        "You may use it for yourself, or inside your company. You may not share, publish "
        "or resell it, or put it in a product."
    ),
    terms_url="https://www.cryptohftdata.com/terms",
    docs_url="https://www.cryptohftdata.com/docs",
    data=[
        SourceChoice(
            id="liquidations",
            name="Liquidations",
            about="Forced closures. Some exchanges publish only a sample, so totals are a "
            "lower limit.",
        ),
        SourceChoice(id="trades", name="Trades", about="Each trade, with price, size and side."),
        SourceChoice(
            id="order-book",
            name="Order book (L2)",
            about="Whole books and every change. Large files.",
        ),
        SourceChoice(
            id="funding",
            name="Mark price and funding",
            about="Mark and index price with the funding rate, as they changed.",
        ),
        SourceChoice(id="open-interest", name="Open interest", about="Open contracts over time."),
    ],
    venues=VENUES,
    notes=[
        "This is a recording by CryptoHFTData, not the exchange's own file.",
        "There is no full list of checksums. Each file is checked against the MD5 that "
        "the server sends with it.",
        "An hour with no file can mean that nothing happened, or a gap in the recording. "
        f"Their list of known gaps: {GAPS}",
    ],
    takes_key=True,
)


def venue(id: str, data: str) -> SourceChoice:
    found = next((v for v in VENUES if v.id == id), None)
    if not found or data not in found.data:
        raise FinThesisError("CryptoHFTData does not record this for that exchange.")
    return found


def _type(venue: str, symbol: str) -> str:
    if venue.endswith("_spot"):
        return "spot"
    dated = re.search(r"_\d{6}$", symbol) or symbol.startswith(("FF_", "FI_"))
    return "future" if dated else "perpetual"


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    venue(exchange, data)
    async with Web(ctx, INFO.name, PACE["anonymous"]) as web:
        response = await web.get(
            f"{API}/symbols", params={"exchange": exchange, "data_type": _FILES[data]}
        )
    try:
        symbols = [str(s) for s in json.loads(response.content)["symbols"]]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("CryptoHFTData's list could not be read.") from None
    return [SourceMarket(symbol=s, label=s, type=_type(exchange, s)) for s in symbols]


def _within(exchange: SourceChoice, first: date, last: date) -> tuple[date, date, list[str]]:
    notes: list[str] = []
    since = date.fromisoformat(exchange.since)
    if first < since:
        notes.append(f"{exchange.name} starts on {since:%-d %b %Y}.")
        first = since
    if exchange.until and last > date.fromisoformat(exchange.until):
        last = date.fromisoformat(exchange.until)
        notes.append(f"{exchange.name} ends on {last:%-d %b %Y}.")
    if last < first:
        raise FinThesisError(" ".join(notes) + " Choose other days.")
    return first, last, notes


def _keys(day: date) -> list[str]:
    return [f"{day}T{hour:02}" for hour in range(24)]


def _needed(
    ctx: Context, name: str, first: date, last: date
) -> tuple[list[tuple[date, int]], int, int]:
    """The hours to ask for, and how many days are here already."""
    held = {str(f.get("key")) for f in engine.held_files(ctx.data, name)}
    nothing = base.Nothing(ctx, name)
    hours: list[tuple[date, int]] = []
    here = 0
    wanted = base.days(first, last)
    for day in wanted:
        missing = [
            (day, hour)
            for hour, key in enumerate(_keys(day))
            if ctx.refresh or (key not in held and key not in nothing)
        ]
        here += not missing
        hours += missing
    return hours, here, len(wanted)


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    first, last = base.over(ctx, first, last)
    exchange = venue(targets[0].venue, data)
    first, last, notes = _within(exchange, first, last)
    files = here = wanted = 0
    for target in targets:
        hours, done, all_days = _needed(ctx, target.dataset(data), first, last)
        files += len(hours)
        here += done
        wanted += all_days
    notes.append("One file for each hour. CryptoHFTData does not say sizes beforehand.")
    if ctx.key:
        seconds = None
        notes.append("With your key there is no request limit; the time depends on your line.")
    else:
        seconds = files
        notes.append("Without a key, 60 files a minute: a day of one market is 24 files.")
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=files,
        seconds=seconds,
        days_here=here,
        days_wanted=wanted,
        notes=notes,
    )


async def token(web: Web, key: str) -> dict[str, str]:
    """A token that lasts four hours. The key itself never goes into an address."""
    try:
        response = await web.post(f"{API}/jwt-token", headers={"X-API-Key": key})
        return {"Authorization": f"Bearer {json.loads(response.content)['jwt_token']}"}
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (400, 401, 403):
            raise FinThesisError("CryptoHFTData did not accept the key.") from None
        raise
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("CryptoHFTData's answer about the key could not be read.") from None


def _parquet(path: Path) -> bool:
    with path.open("rb") as handle:
        start = handle.read(4)
        if path.stat().st_size < 12:
            return False
        handle.seek(-4, 2)
        return start == b"PAR1" == handle.read(4)


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    progress = ctx.progress
    first, last = base.over(ctx, first, last)
    exchange = venue(target.venue, data)
    first, last, notes = _within(exchange, first, last)
    name = target.dataset(data)
    progress.dataset = name
    hours, here, wanted = _needed(ctx, name, first, last)
    progress.days, progress.days_wanted = here, wanted
    if not hours:
        progress.message = " ".join(["You already have this.", *notes])
        return
    base.ask_first(ctx, None, unknown_is_big=data in ("order-book", "trades") and wanted > 7)
    progress.files = len(hours)
    base.ignored(ctx, "cryptohftdata")
    into = ctx.downloads / name
    into.mkdir(parents=True, exist_ok=True)
    nothing = base.Nothing(ctx, name)
    added: list[dict[str, object]] = []
    failed: list[str] = []
    unreachable = empty = 0
    try:
        async with Web(ctx, INFO.name, PACE["keyed" if ctx.key else "anonymous"]) as web:
            headers = await token(web, ctx.key) if ctx.key else None
            for day, hour in hours:
                ctx.check()
                key = f"{day}T{hour:02}"
                file = f"{target.venue}/{day}/{hour:02}/{target.symbol}_{_FILES[data]}.parquet"
                url = f"{API}/download?file={quote(file, safe='/_.-')}"
                progress.message = f"{target.symbol} {day} {hour:02}:00"
                partial = into / f".{uuid.uuid4().hex}.part"
                try:
                    try:
                        arrived = await web.download(url, partial, headers=headers)
                    except httpx.HTTPStatusError as error:
                        if error.response.status_code != 401 or not ctx.key:
                            raise
                        headers = await token(web, ctx.key)
                        arrived = await web.download(url, partial, headers=headers)
                    said = _MD5.fullmatch(arrived.headers.get("etag", ""))
                    if said and said[1] != arrived.md5:
                        raise FinThesisError("It does not match the server's checksum.")
                    if not _parquet(partial):
                        raise FinThesisError("It is not a whole Parquet file.")
                    path = base.place(partial, into / f"{key}.parquet", arrived.sha256)
                    start = base.start_of(day) + hour * 3600 * 10**9
                    added.append(
                        base.entry(
                            path,
                            key,
                            start,
                            start + 3600 * 10**9 - 1,
                            url,
                            source_checksum=f"md5:{said[1]}" if said else None,
                            source_etag=said[1] if said else None,
                        )
                    )
                    nothing.forget(key)
                    unreachable = 0
                    progress.done += 1
                except httpx.HTTPStatusError as error:
                    if error.response.status_code != 404:
                        failed.append(f"{key}: {engine.why(error)}")
                        continue
                    empty += 1
                    progress.done += 1
                    # A recent hour may simply not be published yet.
                    if day < ctx.now() - timedelta(days=2):
                        nothing.add(ctx, key)
                except (httpx.HTTPError, OSError, FinThesisError) as error:
                    failed.append(f"{key}: {engine.why(error)}")
                    unreachable += isinstance(error, httpx.HTTPError)
                    # A full disk or a lost line: asking on would only fail again.
                    if isinstance(error, OSError) or unreachable >= 3:
                        break
                finally:
                    partial.unlink(missing_ok=True)
    finally:
        # What arrived complete is kept, also after Stop.
        base.keep_files(
            ctx,
            target,
            data,
            name,
            added,
            terms=TERMS,
            recorded_by="CryptoHFTData",
            exchange=exchange.name,
        )
        nothing.save()
    if failed:
        raise base.missed(failed, len(hours) - progress.done, len(hours))
    if empty:
        notes.append(
            f"CryptoHFTData has no file for {empty} of {len(hours)} hours: nothing happened, "
            "or the recording has a gap."
        )
    progress.days = wanted
    if empty == len(hours) and not engine.held_files(ctx.data, name):
        progress.message = f"CryptoHFTData has nothing for {target.symbol} on these days. "
        progress.message += " ".join(notes)
        return
    progress.message = " ".join([f"{wanted} of {wanted} days.", *notes])
