"""Deribit: trades, bars, funding, the volatility index and delivery prices, from its public addresses. No key and no account.

https://docs.deribit.com/api-reference/market-data and the Terms of Service,
read on 29 December 2026. Section 4.6 allows Market Data for personal use only,
without publishing or passing it on.

Old trades come from history.deribit.com; the normal address keeps about a day.
Trades are asked for by trade number, a block of numbers at a time: trades that
share a millisecond come in no fixed order, so asking by time could lose or
repeat some. An empty answer does not prove that nothing was traded, so such a
day is not counted as here. Answers are kept exactly as sent.

Mark prices are not offered: on 29 December 2026 get_mark_price_history gave only
about the last five minutes, so no finished day could be had.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from forge.instruments.values import array, obj
from forge.shared.errors import FinThesisError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan, Web

API = "https://www.deribit.com/api/v2/public"
HISTORY = "https://history.deribit.com/api/v2/public"
TERMS_URL = "https://statics.deribit.com/files/TermsofServiceDeribit.pdf"
TERMS = (
    "Deribit's data is for your personal use only. Do not publish it or pass it on "
    "(Terms of Service 4.6)."
)
# Well under the twenty requests a second Deribit allows.
PACE = 5.0
# Trades in one answer, and so the block of trade numbers asked for.
BLOCK = 1000
_MAX_PAGES = 5000
# The list of ended BTC options was 80 MB on 29 December 2026, and it only grows.
_LIST_LIMIT = 512 * 1024**2
# Data choice: Deribit's resolution and the days one answer of 5,000 bars holds.
_BARS = {"bars-1m": ("1", 3), "bars-1h": ("60", 200), "bars-1d": ("1D", 3000)}
# Days in one request run.
_CHUNKS = {"funding": 30, "dvol": 30, "delivery": 3650, "trades": 1}
_CURRENCIES = {"btc": "BTC", "eth": "ETH", "usdc": "USDC"}
_FUTURES = ["trades", "bars-1m", "bars-1h", "bars-1d", "funding"]
_OPTIONS = ["trades", "bars-1m", "bars-1h", "bars-1d"]
_INDEX = ["dvol", "delivery"]

INFO = SourceInfo(
    id="deribit",
    name="Deribit",
    about="Crypto options and futures: trades, bars, funding and the volatility index.",
    terms=TERMS,
    terms_url=TERMS_URL,
    docs_url="https://docs.deribit.com/api-reference/market-data",
    venues=[
        *(
            SourceChoice(id=f"{key}_futures", name=f"{name} futures", data=_FUTURES)
            for key, name in _CURRENCIES.items()
        ),
        *(
            SourceChoice(id=f"{key}_options", name=f"{name} options", data=_OPTIONS)
            for key, name in _CURRENCIES.items()
        ),
        SourceChoice(id="index", name="Volatility index and delivery prices", data=_INDEX),
    ],
    data=[
        SourceChoice(id="trades", kind="trades", name="Every trade"),
        SourceChoice(id="bars-1m", kind="bars", name="Bars, each minute"),
        SourceChoice(id="bars-1h", kind="bars", name="Bars, each hour"),
        SourceChoice(id="bars-1d", kind="bars", name="Bars, each day"),
        SourceChoice(id="funding", kind="funding", name="Hourly funding"),
        SourceChoice(id="dvol", kind="dvol", name="Volatility index (DVOL)"),
        SourceChoice(id="delivery", kind="delivery", name="Delivery prices"),
    ],
    notes=[
        "Deribit gives no past order books or option chains, and FinThesis does not make "
        "them from trades.",
        "Block trades can appear late, so the last days can still change.",
        "Deribit keeps only minutes of mark price history. Each trade has the mark price "
        "of its moment.",
    ],
)


async def _ask(
    web: Web, url: str, params: dict[str, str], limit: int = 40 * 1024**2
) -> tuple[bytes, Any]:
    """The answer as sent, and its result."""
    try:
        response = await web.get(f"{url}?{urlencode(params)}", limit=limit)
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        if status == 429:
            raise FinThesisError("Deribit asks to slow down. Press Continue later.") from None
        if status == 400:
            raise FinThesisError("Deribit does not have this for the chosen market.") from None
        raise FinThesisError(f"Deribit could not be asked: {engine.why(error)}.") from None
    except httpx.HTTPError as error:
        raise FinThesisError(f"Deribit could not be asked: {engine.why(error)}.") from None
    try:
        return response.content, json.loads(response.content)["result"]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("Deribit's answer could not be read.") from None


def _note(item: dict[str, Any]) -> str:
    expires = item.get("expiration_timestamp")
    # Perpetuals carry a date far in the future.
    if not expires or "PERPETUAL" in str(item.get("instrument_name")):
        return ""
    day = datetime.fromtimestamp(expires / 1000, UTC).date()
    return f"{'expires' if item.get('is_active') else 'expired'} {day:%-d %b %Y}"


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    if exchange == "index":
        if data == "dvol":
            return [
                SourceMarket(symbol=f"{c}-DVOL", label=f"{c} volatility index", type="spot",
                             base=c, quote="USD")
                for c in ("BTC", "ETH")
            ]  # fmt: skip
        return [
            SourceMarket(symbol=name, label=name.replace("_", " ").upper(), type="spot",
                         base=name.split("_")[0].upper(), quote=name.split("_")[1].upper())
            for name in ("btc_usd", "eth_usd", "btc_usdc", "eth_usdc")
        ]  # fmt: skip
    currency_key, _, kind = exchange.partition("_")
    if currency_key not in _CURRENCIES or kind not in ("futures", "options"):
        raise FinThesisError("Choose what to list.")
    found: dict[str, SourceMarket] = {}
    async with Web(ctx, INFO.name, PACE) as web:
        # Ended contracts are a list of their own, on the address for old data.
        for url, expired in ((API, "false"), (HISTORY, "true")):
            params = {
                "currency": _CURRENCIES[currency_key],
                "kind": kind.removesuffix("s"),
                "expired": expired,
            }
            _, result = await _ask(web, f"{url}/get_instruments", params, _LIST_LIMIT)
            # What ends last first: the live ones, then the newest of the ended.
            items = [obj(item) for item in array(result)]
            items.sort(key=lambda item: str(item.get("expiration_timestamp")), reverse=True)
            for item in items:
                name = str(item.get("instrument_name") or "")
                if not name or len(name) > 60 or " " in name:
                    continue
                perpetual = name.endswith("-PERPETUAL")
                if data == "funding" and not perpetual:
                    continue
                found.setdefault(
                    name,
                    SourceMarket(
                        symbol=name,
                        label=name,
                        type="option"
                        if kind == "options"
                        else "perpetual"
                        if perpetual
                        else "future",
                        base=str(item.get("base_currency") or _CURRENCIES[currency_key]),
                        quote=str(item.get("quote_currency") or "USD"),
                        note=_note(item),
                    ),
                )
    if not found:
        raise FinThesisError("Deribit sent no instruments for this.")
    return list(found.values())


def _check(data: str) -> None:
    if data not in _BARS and data not in _CHUNKS:
        raise FinThesisError("The source does not have this.")


def chunks(data: str, missing: list[date]) -> Iterator[tuple[date, date]]:
    size = _BARS[data][1] if data in _BARS else _CHUNKS[data]
    run: list[date] = []
    for day in missing:
        if run and (day != run[-1] + timedelta(days=1) or len(run) == size):
            yield run[0], run[-1]
            run = []
        run.append(day)
    if run:
        yield run[0], run[-1]


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    """Only reads what is on this computer."""
    _check(data)
    first, last = base.over(ctx, first, last)
    wanted = base.days(first, last)
    requests = 0
    here: list[int] = []
    for target in targets:
        have = base.held(ctx, target.dataset(data))
        missing = [d for d in wanted if ctx.refresh or d not in have]
        here.append(len(wanted) - len(missing))
        requests += sum(1 for _ in chunks(data, missing))
    notes: list[str] = []
    if data == "trades":
        notes.append(
            "Trades come 1,000 at a time, so a busy day of a perpetual takes many requests "
            "and some minutes."
        )
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=requests,
        seconds=math.ceil(requests / PACE) if requests else 0,
        days_here=min(here),
        days_wanted=len(wanted),
        notes=notes,
    )


Page = tuple[str, bytes]


def _ms(day: date) -> int:
    return base.start_of(day) // 10**6


async def _trades(ctx: Context, web: Web, symbol: str, day: date) -> list[Page]:
    """Every trade of one day, by blocks of trade numbers."""
    start, end = _ms(day), _ms(day + timedelta(days=1)) - 1
    by_time = {
        "instrument_name": symbol,
        "start_timestamp": str(start),
        "end_timestamp": str(end),
        "count": "10",
        "sorting": "asc",
        "include_old": "true",
    }
    _, result = await _ask(web, f"{HISTORY}/get_last_trades_by_instrument_and_time", by_time)
    if not result["trades"]:
        return []
    # A little before the first one seen: the notebook keeps only the day's trades.
    number = max(1, min(int(t["trade_seq"]) for t in result["trades"]) - 100)
    pages: list[Page] = []
    while True:
        ctx.check()
        params = {
            "instrument_name": symbol,
            "start_seq": str(number),
            "end_seq": str(number + BLOCK - 1),
            "count": str(BLOCK),
            "sorting": "asc",
            "include_old": "true",
        }
        url = f"{HISTORY}/get_last_trades_by_instrument"
        content, result = await _ask(web, url, params)
        trades = result["trades"]
        if not trades:
            return pages
        pages.append((f"{url}?{urlencode(params)}", content))
        ctx.progress.bytes += len(content)
        ctx.progress.message = f"{symbol} {day}: {len(pages):,} thousand trade numbers read"
        if max(int(t["timestamp"]) for t in trades) > end:
            return pages
        if len(pages) >= _MAX_PAGES:
            raise FinThesisError("Deribit kept sending more trades. This day is too large.")
        number += BLOCK


async def _rows(
    ctx: Context, web: Web, target: SourceTarget, data: str, first: date, last: date
) -> list[Page]:
    """One request run of anything but trades."""
    start, end = _ms(first), _ms(last + timedelta(days=1)) - 1
    span = {"start_timestamp": str(start), "end_timestamp": str(end)}
    pages: list[Page] = []

    async def take(method: str, params: dict[str, str]) -> Any:
        url = f"{API}/{method}"
        content, result = await _ask(web, url, params)
        pages.append((f"{url}?{urlencode(params)}", content))
        ctx.progress.bytes += len(content)
        return result

    if data in _BARS:
        params = {"instrument_name": target.symbol, "resolution": _BARS[data][0], **span}
        result = await take("get_tradingview_chart_data", params)
        return pages if result.get("ticks") else []
    if data == "funding":
        # The start is left out of the answer, so ask from just before midnight.
        params = {"instrument_name": target.symbol, **span, "start_timestamp": str(start - 1)}
        result = await take("get_funding_rate_history", params)
        return pages if result else []
    if data == "dvol":
        currency = target.symbol.split("-")[0]
        params = {"currency": currency, "resolution": "3600", **span}
        found = False
        while True:
            result = await take("get_volatility_index_data", params)
            found = found or bool(result.get("data"))
            following = result.get("continuation")
            if not following or len(pages) >= _MAX_PAGES:
                return pages if found else []
            params = params | {"end_timestamp": str(following)}
    offset = 0
    found = False
    while True:
        params = {"index_name": target.symbol, "offset": str(offset), "count": "1000"}
        result = await take("get_delivery_prices", params)
        rows = [obj(row) for row in array(obj(result).get("data"))]
        dates = [str(row.get("date")) for row in rows]
        found = found or any(str(first) <= one <= str(last) for one in dates)
        offset += len(rows)
        oldest = min(dates, default="")
        if not rows or oldest < str(first) or offset >= int(result.get("records_total") or 0):
            return pages if found else []


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    _check(data)
    first, last = base.over(ctx, first, last)
    progress = ctx.progress
    name = target.dataset(data)
    progress.dataset = name
    wanted = base.days(first, last)
    have = base.held(ctx, name)
    missing = [d for d in wanted if ctx.refresh or d not in have]
    progress.days, progress.days_wanted = len(wanted) - len(missing), len(wanted)
    if not missing:
        progress.message = "You already have this."
        return
    base.ignored(ctx, "deribit")
    progress.files = sum(1 for _ in chunks(data, missing))
    empty: list[date] = []
    async with Web(ctx, INFO.name, PACE) as web:
        for start, end in chunks(data, missing):
            ctx.check()
            progress.message = f"{target.symbol} {start} to {end}"
            if data == "trades":
                pages = await _trades(ctx, web, target.symbol, start)
            else:
                pages = await _rows(ctx, web, target, data, start, end)
            added: list[dict[str, object]] = []
            for number, (url, content) in enumerate(pages, 1):
                stem = f"{start}_{end}.{number:05d}.{hashlib.sha256(content).hexdigest()[:8]}"
                path = ctx.downloads / name / f"{stem}.json"
                base.write_atomic(path, content)
                key = f"{start}_{end}_{number:05d}"
                added.append(base.entry(path, key, base.start_of(start), base.end_of(end), url))
            # A run is added whole or not at all, so a stop leaves no half day.
            base.keep_files(ctx, target, data, name, added, terms=TERMS)
            if not added:
                empty.extend(base.days(start, end))
            progress.done += 1
    progress.days = len(wanted) - len(empty)
    notes = [f"{progress.days} of {len(wanted)} days."]
    if empty:
        notes.append(
            f"Deribit sent nothing for {len(empty)}. That does not prove nothing was traded."
        )
    if len(empty) == len(missing):
        raise FinThesisError(" ".join(notes))
    if last >= ctx.now() - timedelta(days=3):
        notes.append("The last days can still change.")
    progress.message = " ".join(notes)
