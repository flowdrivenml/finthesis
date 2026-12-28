"""Massive (it was called Polygon.io): US stocks with the person's own key.

https://massive.com/docs/rest/stocks, the individual terms and the market data
terms, read on 28 December 2026. The key goes only in the Authorization header,
only to api.massive.com. Answers are kept exactly as sent; only missing days are
asked for again. Split-adjusted bars are a dataset of their own for one range of
days, because a later split changes all of them.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import httpx

from forge.shared.errors import FinThesisError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan
from .rules import RuledWeb, Rules

HOST = "api.massive.com"
API = f"https://{HOST}"
NEW_YORK = ZoneInfo("America/New_York")
PACE = 4.0
_LIMIT = "50000"
# What the free plan allows in a minute.
_FREE = 5
_MAX_PAGES = 1000
_MARKET_DATA = "https://massive.com/legal/market-data-terms-of-service"

RULES = Rules(
    source="massive",
    title="Massive data is for your personal use only.",
    lines=[
        "Personal use only. Not for a business or an employer.",
        "No training of machine learning models with this data, unless Massive allows it. "
        "This includes your own trading model. Charts, statistics and testing strategies are fine.",
        "When your plan ends, delete the data within 30 days. Moving to a smaller plan counts "
        "for the data the new plan does not include.",
        "Do not share it.",
    ],
    agree="I'll follow these rules, and I accept Massive's terms.",
    links={
        "Massive's terms": "https://massive.com/legal/individuals-terms-of-service",
        "Their market data terms": _MARKET_DATA,
    },
)
TRAINING = RULES.lines[1]
TERMS = f"{RULES.title} {' '.join(RULES.lines)} {_MARKET_DATA}"

_BARS = {"1m": "minute", "1h": "hour", "1d": "day"}
_LONG = {"1m": "1 minute", "1h": "1 hour", "1d": "1 day"}

INFO = SourceInfo(
    id="massive",
    name="Massive",
    about="US stocks with your own Massive account (it was called Polygon.io).",
    terms="Uses your own account. FinThesis isn't made or endorsed by Massive.",
    terms_url=_MARKET_DATA,
    docs_url="https://massive.com/docs/rest/stocks/overview",
    data=[
        *[
            SourceChoice(
                id=f"bars-{key}",
                kind="bars",
                name=f"Bars, {_LONG[key]}, as traded",
                about="Open, high, low, close and volume. A time without a trade has no bar.",
            )
            for key in _BARS
        ],
        *[
            SourceChoice(
                id=f"bars-{key}-split",
                kind="bars",
                name=f"Bars, {_LONG[key]}, adjusted for splits",
                about="Kept apart from bars as traded, one set for each range of days.",
            )
            for key in _BARS
        ],
        SourceChoice(
            id="trades",
            kind="trades",
            name="Every trade",
            about="Only if your plan includes trades. A busy stock has very large days.",
        ),
    ],
    notes=[
        "Days are New York time. From 7 December 2026 a trading day starts at 9 PM the "
        "evening before.",
        "The free plan allows 5 requests a minute and holds about two years. What your own "
        "plan includes shows in the answers: https://massive.com/pricing",
        "Stocks only for now. Options, indices, forex, futures and daily files come later.",
    ],
    takes_key=True,
    key_required=True,
    key_url="https://massive.com/dashboard/keys",
    searches=True,
    days_note="Whole trading days, New York time",
    paid_data=["trades"],
    rules=RULES,
)


def _web(ctx: Context) -> RuledWeb:
    return RuledWeb(ctx, INFO.name, PACE, RULES)


def _bearer(key: str | None) -> dict[str, str]:
    if not key:
        raise FinThesisError("Save your Massive key first.")
    return {"Authorization": f"Bearer {key}"}


def _why(error: httpx.HTTPError) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status == 401:
            return "Massive did not accept your key."
        if status == 403:
            return "Your plan may not include this, or the day isn't ready yet."
        if status == 429:
            return "Massive's request limit is reached. Press Continue later."
    return f"Massive could not be asked: {engine.why(error)}."


async def _ask(web: RuledWeb, url: str, key: str | None) -> bytes:
    headers = _bearer(key)
    try:
        response = await web.get(url, headers=headers)
    except httpx.HTTPError as error:
        raise FinThesisError(_why(error)) from None
    return response.content


def _results(content: bytes) -> tuple[list[dict[str, object]], str]:
    try:
        said = json.loads(content)
        if said.get("status") not in ("OK", "DELAYED"):
            raise ValueError
        results = said.get("results") or []
        if not isinstance(results, list):
            raise ValueError
        return results, str(said.get("next_url") or "")
    except (ValueError, AttributeError):
        raise FinThesisError("Massive's answer could not be read.") from None


def _next(url: str) -> str:
    """The next page, only on Massive's own host and never with a key in it."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != HOST:
        raise FinThesisError(
            "Massive's answer pointed somewhere else. Your key was not sent there."
        )
    query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() != "apikey"]
    return urlunsplit(parts._replace(query=urlencode(query)))


async def check_key(ctx: Context, key: str) -> None:
    async with _web(ctx) as web:
        await _ask(web, f"{API}/v3/reference/tickers?market=stocks&limit=1", key)


async def search(ctx: Context, data: str, words: str) -> list[SourceMarket]:
    if not words.strip():
        raise FinThesisError("Write a symbol or a company's name.")
    query = urlencode(
        {"market": "stocks", "search": words.strip(), "active": "true", "limit": "100"}
    )
    async with _web(ctx) as web:
        results, _ = _results(await _ask(web, f"{API}/v3/reference/tickers?{query}", ctx.key))
    found: list[SourceMarket] = []
    for item in results:
        symbol = str(item.get("ticker") or "")
        if symbol and len(symbol) <= 20 and symbol.isprintable() and " " not in symbol:
            found.append(
                SourceMarket(
                    symbol=symbol,
                    label=f"{symbol}, {item.get('name') or ''}".rstrip(", "),
                    type="stock",
                    base=symbol,
                    quote="USD",
                )
            )
    if not found:
        raise FinThesisError(f"Massive knows no US stock for “{words.strip()}”.")
    return found


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    raise FinThesisError("Search for a symbol or a name.")


def _today(ctx: Context) -> date:
    return ctx.today or datetime.now(NEW_YORK).date()


def _over(ctx: Context, first: date, last: date) -> tuple[date, date]:
    last = min(last, _today(ctx) - timedelta(days=1))
    if last < first:
        raise FinThesisError("Choose days that are already over.")
    return first, last


def dataset(target: SourceTarget, data: str, first: date, last: date) -> str:
    return target.dataset(f"{data}-{first}-{last}" if data.endswith("-split") else data)


def held(ctx: Context, name: str) -> set[date]:
    """The days whose every page is here."""
    found: set[date] = set()
    for file in engine.held_files(ctx.data, name):
        parts = str(file.get("key") or "").split("_")
        if len(parts) == 3:
            found.update(base.days(date.fromisoformat(parts[0]), date.fromisoformat(parts[1])))
    return found


def chunks(ctx: Context, data: str, missing: list[date]) -> Iterator[tuple[date, date]]:
    """Runs of missing days, each one request or a few. The newest days go alone,
    so that a day that isn't ready yet is asked again later."""
    size = 1 if data == "trades" else 365 if data.startswith("bars-1d") else 30
    recent = _today(ctx) - timedelta(days=3)
    run: list[date] = []
    for day in missing:
        if run and (day != run[-1] + timedelta(days=1) or len(run) == size or day >= recent):
            yield run[0], run[-1]
            run = []
        run.append(day)
    if run:
        yield run[0], run[-1]


def address(symbol: str, data: str, first: date, last: date) -> str:
    ticker = quote(symbol, safe="")
    if data == "trades":
        query = urlencode(
            {"timestamp": first.isoformat(), "order": "asc", "sort": "timestamp", "limit": _LIMIT}
        )
        return f"{API}/v3/trades/{ticker}?{query}"
    span = _BARS[data.split("-")[1]]
    adjusted = "true" if data.endswith("-split") else "false"
    query = urlencode({"adjusted": adjusted, "sort": "asc", "limit": _LIMIT})
    return f"{API}/v2/aggs/ticker/{ticker}/range/1/{span}/{first}/{last}?{query}"


def _check_data(data: str) -> None:
    if data not in {choice.id for choice in INFO.data}:
        raise FinThesisError("The source does not have this.")


def _missing(
    ctx: Context, target: SourceTarget, data: str, first: date, last: date
) -> tuple[list[date], list[date]]:
    wanted = base.days(first, last)
    have = held(ctx, dataset(target, data, first, last))
    return wanted, [d for d in wanted if ctx.refresh or d not in have]


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    """Only reads what is on this computer."""
    _check_data(data)
    first, last = _over(ctx, first, last)
    requests = 0
    here: list[int] = []
    for target in targets:
        wanted, missing = _missing(ctx, target, data, first, last)
        requests += sum(1 for _ in chunks(ctx, data, missing))
        here.append(len(wanted) - len(missing))
    wanted = base.days(first, last)
    notes: list[str] = []
    if requests > _FREE:
        minutes = math.ceil((requests - _FREE) / _FREE)
        notes.append(
            f"At least {requests} requests. On the free plan, {_FREE} a minute, that is about "
            f"{minutes} {'minute' if minutes == 1 else 'minutes'} or more; paid plans have no limit."
        )
    if data == "trades":
        notes.append("A day of trades for a busy stock can take many requests and much space.")
    if data.endswith("-split"):
        notes.append("Adjusted for the splits Massive knows on the day you download.")
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=requests,
        days_here=min(here),
        days_wanted=len(wanted),
        notes=notes,
    )


async def _chunk(
    ctx: Context, web: RuledWeb, target: SourceTarget, data: str, first: date, last: date
) -> list[dict[str, object]]:
    """Every page of one run of days, or nothing: a half answer is never kept as days."""
    folder = ctx.downloads / dataset(target, data, first, last)
    url = address(target.symbol, data, first, last)
    pages: list[tuple[str, bytes]] = []
    empty = True
    while url:
        content = await _ask(web, url, ctx.key)
        results, more = _results(content)
        empty = empty and not results
        pages.append((url, content))
        ctx.progress.bytes += len(content)
        if len(pages) > _MAX_PAGES:
            raise FinThesisError("Massive kept sending more pages. Choose fewer days.")
        url = _next(more) if more else ""
    # A day that just ended may not be there yet.
    if empty and last >= _today(ctx) - timedelta(days=3):
        return []
    files: list[dict[str, object]] = []
    for number, (asked, content) in enumerate(pages, 1):
        sha = hashlib.sha256(content).hexdigest()
        path = folder / f"{first}_{last}.{number:04d}.{sha[:8]}.json"
        base.write_atomic(path, content)
        files.append(
            base.entry(
                path,
                f"{first}_{last}_{number:04d}",
                base.start_of(first),
                base.end_of(last),
                asked,
            )
        )
    return files


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    _check_data(data)
    first, last = _over(ctx, first, last)
    progress = ctx.progress
    split = data.endswith("-split")
    name = dataset(target, data, first, last)
    progress.dataset = name
    wanted, missing = _missing(ctx, target, data, first, last)
    progress.days, progress.days_wanted = len(wanted) - len(missing), len(wanted)
    if not missing:
        progress.message = "You already have this."
        return
    _bearer(ctx.key)
    runs = list(chunks(ctx, data, missing))
    progress.files = len(runs)
    base.ask_first(ctx, None, unknown_is_big=data == "trades" and len(runs) > 5)
    base.ignored(ctx, "massive")
    added: list[dict[str, object]] = []
    failed: list[str] = []
    try:
        async with _web(ctx) as web:
            for start, end in runs:
                ctx.check()
                progress.message = f"{target.symbol} {start} to {end}"
                try:
                    files = await _chunk(ctx, web, target, data, start, end)
                except (FinThesisError, OSError) as error:
                    failed.append(str(error))
                    # A wrong key or a withdrawn yes fails every time.
                    if "key" in str(error) or "rules" in str(error) or len(failed) >= 3:
                        break
                    continue
                added.extend(files)
                progress.done += 1
                if files:
                    progress.days += len(base.days(start, end))
    finally:
        base.keep_files(
            ctx,
            target,
            data,
            name,
            added,
            terms=TERMS,
            adjusted="splits" if split else "as traded",
        )
    if failed:
        raise FinThesisError(f"{progress.days} of {len(wanted)} days are here. {failed[0]}")
    waiting = len(wanted) - progress.days
    progress.message = f"{progress.days} of {len(wanted)} days." + (
        " The newest ones are not there yet." if waiting else ""
    )
