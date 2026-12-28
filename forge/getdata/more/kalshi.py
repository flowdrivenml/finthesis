"""Kalshi: one market's prices and trades, for the person's own trading there.

https://docs.kalshi.com/getting_started/historical_data and the Developer
Agreement, read on 28 December 2026. No key. Nothing at all is asked, also not
the list of markets, before the rule is accepted. Newer and older data are in two
places. Data only moves from the newer to the older one, so the newer is read
first and the older after it; then nothing can slip between them. Answers are
kept exactly as sent, and prices stay the text Kalshi wrote.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from forge.shared.errors import FinThesisError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan
from .rules import RuledWeb, Rules

API = "https://external-api.kalshi.com/trade-api/v2"
# Few requests; Kalshi asks for it.
PACE = 2.0
_MAX_PAGES = 500
_SERIES_SHOWN = 5
AGREEMENT = "https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf"

RULES = Rules(
    source="kalshi",
    title="Kalshi data is only for your own trading on Kalshi.",
    lines=[
        "You can test strategies you plan to trade there. General research isn't allowed, "
        "even on your own computer."
    ],
    agree="I'll use it only for my own Kalshi trading, and I accept Kalshi's Developer Agreement.",
    links={"Kalshi's Developer Agreement": AGREEMENT},
    revocable=True,
)
TERMS = f"{RULES.title} {' '.join(RULES.lines)} {AGREEMENT}"

# A choice of data: minutes in a bar, and the days one request of at most 5,000 bars holds.
_BARS = {"bars-1m": (1, 3), "bars-1h": (60, 200), "bars-1d": (1440, 5000)}
_TRADE_DAYS = 30

INFO = SourceInfo(
    id="kalshi",
    name="Kalshi",
    about="Prices and trades of one Kalshi market, for your own trading there.",
    terms="FinThesis isn't made or endorsed by Kalshi.",
    terms_url=AGREEMENT,
    docs_url="https://docs.kalshi.com/getting_started/historical_data",
    data=[
        SourceChoice(id="bars-1m", kind="bars", name="Prices, each minute"),
        SourceChoice(id="bars-1h", kind="bars", name="Prices, each hour"),
        SourceChoice(id="bars-1d", kind="bars", name="Prices, each day"),
        SourceChoice(id="trades", kind="trades", name="Every trade"),
    ],
    notes=[
        "A price of 0.56 means the market sees a chance of about 56%.",
        "Kalshi's agreement is for Kalshi members.",
        "Kalshi publishes no past order book. Bars hold the best prices to buy and to sell.",
    ],
    searches=True,
    days_note="Whole days, UTC",
    rules=RULES,
)


def _web(ctx: Context) -> RuledWeb:
    return RuledWeb(ctx, INFO.name, PACE, RULES)


async def _ask(web: RuledWeb, path: str, params: dict[str, str]) -> bytes | None:
    """The answer as sent; None when Kalshi has nothing at this address."""
    url = f"{API}{path}" + (f"?{urlencode(params)}" if params else "")
    try:
        response = await web.get(url)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            return None
        if error.response.status_code == 429:
            raise FinThesisError("Kalshi asks to slow down. Press Continue later.") from None
        raise FinThesisError(f"Kalshi could not be asked: {engine.why(error)}.") from None
    except httpx.HTTPError as error:
        raise FinThesisError(f"Kalshi could not be asked: {engine.why(error)}.") from None
    return response.content


def _read(content: bytes | None, key: str) -> Any:
    try:
        if content is None:
            raise ValueError
        return json.loads(content)[key]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("Kalshi's answer could not be read.") from None


def _moment(text: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _day(text: object) -> date | None:
    found = _moment(text)
    return found.date() if found else None


async def _series(ctx: Context, web: RuledWeb) -> list[dict[str, Any]]:
    """Kalshi's kinds of questions; read once a day."""
    saved = ctx.downloads / ".lists" / "kalshi.series"
    try:
        if time.time() - saved.stat().st_mtime < 86_400:
            return json.loads(saved.read_bytes())
    except (OSError, ValueError):
        pass
    found = _read(await _ask(web, "/series", {"include_volume": "true"}), "series")
    base.write_atomic(saved, json.dumps(found).encode())
    return found


def _choice(market: dict[str, Any], series: str, question: str) -> SourceMarket | None:
    ticker = str(market.get("ticker") or "")
    if not ticker or len(ticker) > 60 or " " in ticker or not ticker.isprintable():
        return None
    closes = _day(market.get("close_time"))
    note = f"closes {closes}" if closes else ""
    if result := market.get("result"):
        note = f"closed {closes}, result: {result}"
    return SourceMarket(
        symbol=ticker,
        label=str(market.get("yes_sub_title") or market.get("title") or ticker),
        type="event",
        base=series,
        quote="USD",
        group=question or str(market.get("title") or ticker),
        note=note,
    )


async def search(ctx: Context, data: str, words: str) -> list[SourceMarket]:
    wanted = words.lower().split()
    if not wanted:
        raise FinThesisError("Write some words of the question.")
    found: dict[str, SourceMarket] = {}
    async with _web(ctx) as web:

        def holds(item: dict[str, Any]) -> bool:
            text = " ".join(
                [str(item.get(k) or "") for k in ("title", "ticker", "category")]
                + [str(tag) for tag in item.get("tags") or []]
            ).lower()
            return all(word in text for word in wanted)

        series = [item for item in await _series(ctx, web) if holds(item)]
        series.sort(key=lambda item: -float(item.get("volume_fp") or 0))
        for item in series[:_SERIES_SHOWN]:
            ticker = str(item.get("ticker") or "")
            params = {"series_ticker": ticker, "with_nested_markets": "true", "limit": "200"}
            questions: dict[str, str] = {}
            for event in _read(await _ask(web, "/events", params), "events"):
                title = str(event.get("title") or "")
                questions[str(event.get("event_ticker"))] = title
                for market in event.get("markets") or []:
                    if choice := _choice(market, ticker, title):
                        found[choice.symbol] = choice
            # Markets that ended long ago are only in the older place.
            older = await _ask(web, "/historical/markets", {"series_ticker": ticker})
            for market in _read(older, "markets") if older else []:
                question = questions.get(str(market.get("event_ticker")), "")
                if choice := _choice(market, ticker, question):
                    found.setdefault(choice.symbol, choice)
    if not found:
        raise FinThesisError(
            f"No Kalshi question matches “{words.strip()}”. Try fewer or other words."
        )
    return list(found.values())


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    raise FinThesisError("Search for a question.")


def _check_data(data: str) -> None:
    if data not in _BARS and data != "trades":
        raise FinThesisError("The source does not have this.")


def chunks(data: str, missing: list[date]) -> Iterator[tuple[date, date]]:
    size = _BARS[data][1] if data in _BARS else _TRADE_DAYS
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
    _check_data(data)
    first, last = base.over(ctx, first, last)
    wanted = base.days(first, last)
    requests = 0
    here: list[int] = []
    for target in targets:
        have = base.held(ctx, target.dataset(data))
        missing = [d for d in wanted if ctx.refresh or d not in have]
        here.append(len(wanted) - len(missing))
        requests += sum(1 for _ in chunks(data, missing))
    notes = ["Days before a market opened or after it closed have nothing."]
    if data == "trades":
        notes.append("A busy market has many trades, sent 1,000 at a time.")
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=requests,
        seconds=math.ceil(requests * 3 / PACE) if requests else 0,
        days_here=min(here),
        days_wanted=len(wanted),
        notes=notes,
    )


async def _market(web: RuledWeb, ticker: str) -> tuple[dict[str, Any], str, bytes]:
    """The market as it is now, from whichever place has it."""
    path = f"/markets/{quote(ticker, safe='')}"
    for address in (path, f"/historical{path}"):
        if content := await _ask(web, address, {}):
            return _read(content, "market"), f"{API}{address}", content
    raise FinThesisError(f"Kalshi has no market {ticker}.")


async def _cutoff(web: RuledWeb, field: str) -> int:
    content = await _ask(web, "/historical/cutoff", {})
    moment = _moment(_read(content, field))
    if not moment:
        raise FinThesisError("Kalshi's answer could not be read.")
    return int(moment.timestamp())


Page = tuple[str, bytes]


async def _candles(
    web: RuledWeb, target: SourceTarget, data: str, older: bool, first: date, last: date
) -> tuple[list[Page], int]:
    """The place the cutoff names first, the other one if it has nothing."""
    ticker = quote(target.symbol, safe="")
    live = f"/series/{quote(target.base or '', safe='')}/markets/{ticker}/candlesticks"
    old = f"/historical/markets/{ticker}/candlesticks"
    params = {
        # A bar that ends at midnight belongs to the day before.
        "start_ts": str(base.start_of(first) // 10**9 + 1),
        "end_ts": str(base.start_of(last + timedelta(days=1)) // 10**9),
        "period_interval": str(_BARS[data][0]),
    }
    empty: list[Page] = []
    for path in (old, live) if older else (live, old):
        content = await _ask(web, path, params)
        if content is None:
            continue
        rows = _read(content, "candlesticks")
        page = [(f"{API}{path}?{urlencode(params)}", content)]
        if rows:
            return page, len(rows)
        empty = empty or page
    if not empty:
        raise FinThesisError("Kalshi has no prices for this market.")
    return empty, 0


async def _trades(
    web: RuledWeb, target: SourceTarget, path: str, first: date, last: date
) -> tuple[list[Page], int]:
    params = {
        "ticker": target.symbol,
        "min_ts": str(base.start_of(first) // 10**9),
        "max_ts": str(base.start_of(last + timedelta(days=1)) // 10**9),
        "limit": "1000",
    }
    pages: list[Page] = []
    rows = 0
    cursor = ""
    while True:
        asked = params | ({"cursor": cursor} if cursor else {})
        content = await _ask(web, path, asked)
        rows += len(_read(content, "trades"))
        pages.append((f"{API}{path}?{urlencode(asked)}", content or b""))
        cursor = str(json.loads(content or b"{}").get("cursor") or "")
        if not cursor:
            return pages, rows
        if len(pages) >= _MAX_PAGES:
            raise FinThesisError("Kalshi kept sending more pages. Choose fewer days.")


async def _both(
    web: RuledWeb, target: SourceTarget, first: date, last: date
) -> tuple[list[Page], int]:
    """Trades from the newer place and then the older one.

    A trade only ever moves from newer to older, and the cutoff is asked again in
    between, so one that moved during the download is still found. A trade in both
    has the same trade_id and is counted once by the notebook.
    """
    start = base.start_of(first) // 10**9
    end = base.start_of(last + timedelta(days=1)) // 10**9
    pages: list[Page] = []
    rows = 0
    if end >= await _cutoff(web, "trades_created_ts"):
        pages, rows = await _trades(web, target, "/markets/trades", first, last)
    if start < await _cutoff(web, "trades_created_ts"):
        older, more = await _trades(web, target, "/historical/trades", first, last)
        pages, rows = pages + older, rows + more
    return pages, rows


def _file(
    ctx: Context, name: str, key: str, stem: str, page: Page, first: date, last: date
) -> dict[str, object]:
    url, content = page
    path = ctx.downloads / name / f"{stem}.{hashlib.sha256(content).hexdigest()[:8]}.json"
    base.write_atomic(path, content)
    return base.entry(path, key, base.start_of(first), base.end_of(last), url)


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    _check_data(data)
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
    base.ignored(ctx, "kalshi")
    added: list[dict[str, object]] = []
    rows = 0
    notes: list[str] = []
    try:
        async with _web(ctx) as web:
            # Before anything else, where the older data begins.
            settled_cutoff = await _cutoff(web, "market_settled_ts")
            market, address, content = await _market(web, target.symbol)
            opened, closed = _day(market.get("open_time")), _day(market.get("close_time"))
            settled = _moment(market.get("settlement_ts"))
            older = bool(settled and settled.timestamp() < settled_cutoff)
            alive = [
                d for d in missing if (not opened or d >= opened) and (not closed or d <= closed)
            ]
            progress.files = sum(1 for _ in chunks(data, alive))
            for start, end in chunks(data, alive):
                ctx.check()
                progress.message = f"{target.symbol} {start} to {end}"
                if data == "trades":
                    pages, found = await _both(web, target, start, end)
                else:
                    pages, found = await _candles(web, target, data, older, start, end)
                for number, page in enumerate(pages, 1):
                    added.append(
                        _file(
                            ctx,
                            name,
                            f"{start}_{end}_{number:04d}",
                            f"{start}_{end}.{number:04d}",
                            page,
                            start,
                            end,
                        )
                    )
                    progress.bytes += len(page[1])
                rows += found
                progress.done += 1
            # Once it has ended, the days before it opened and after it closed are
            # complete too: nothing can appear in them.
            ended = bool(market.get("result"))
            covered = wanted if ended else alive
            if covered:
                key = f"{covered[0]}_{covered[-1]}_market" if ended else "market"
                page = (address, content)
                added.append(_file(ctx, name, key, "market", page, covered[0], covered[-1]))
            progress.days = len(wanted)
            if len(alive) < len(missing):
                notes.append(f"The market was open from {opened} to {closed}.")
            if ended:
                notes.append(f"It has ended, with the result: {market['result']}.")
    finally:
        base.keep_files(ctx, target, data, name, added, terms=TERMS)
    if not rows:
        notes.insert(0, "No price or trade in these days.")
    progress.message = " ".join([f"{progress.days} of {len(wanted)} days.", *notes])
