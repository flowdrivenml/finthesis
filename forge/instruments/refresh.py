"""Refresh the list from the exchanges. Only ever called when the user asks."""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import polars as pl

from forge.instruments import store, through_ccxt
from forge.instruments.exchanges import ADAPTERS
from forge.instruments.exchanges.base import Api, Exchange, Fetch
from forge.instruments.model import Item, Row
from forge.instruments.values import dump, obj, text
from forge.lab.environments import selection
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import open_configured_http_client
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock
from forge.shared.paths import ProjectPaths


@dataclass
class SectionResult:
    section: str
    ok: bool
    count: int = 0
    added: int = 0
    changed: int = 0
    gone: int = 0
    skipped: int = 0
    message: str = ""


@dataclass
class ExchangeResult:
    exchange: str
    sections: list[SectionResult] = field(default_factory=list[SectionResult])
    types: dict[str, int] = field(default_factory=dict[str, int])
    seconds: float = 0.0
    message: str = ""

    @property
    def ok(self) -> bool:
        return not self.message and all(section.ok for section in self.sections)


def names(
    exchanges: Sequence[str], data_root: Path | None = None, paths: ProjectPaths | None = None
) -> list[str]:
    """The named exchanges, or every exchange on show. A new one must be one CCXT has."""
    added = store.chosen(data_root).exchanges if data_root else []
    chosen = list(dict.fromkeys(exchanges)) or [*ADAPTERS, *added]
    unknown = sorted(set(chosen) - set(ADAPTERS) - set(added))
    if unknown:
        if data_root is None or paths is None:
            raise FinThesisError(
                f"Unknown exchange: {', '.join(unknown)}. Choose from {', '.join(ADAPTERS)}."
            )
        found = through_ccxt.installation(paths, store.chosen(data_root).environment)
        if found is None:
            raise FinThesisError(
                f"Unknown exchange: {', '.join(unknown)}. More exchanges need CCXT, which "
                "Studio installs from the CCXT page."
            )
        missing = sorted(set(unknown) - set(through_ccxt.listing(paths, found.environment)))
        if missing:
            raise FinThesisError(f"CCXT {found.version} does not offer {', '.join(missing)}.")
    return chosen


def _why(error: BaseException) -> str:
    """A reason in plain words."""
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status in (403, 451):
            return f"The exchange refused this computer or country (HTTP {status})."
        if status == 429:
            return "The exchange asked to slow down. Try again later."
        return f"The exchange answered with HTTP {status}."
    if isinstance(error, httpx.TimeoutException):
        return "The exchange did not answer in time."
    if isinstance(error, httpx.HTTPError):
        return str(error) if "size limit" in str(error) else "The exchange could not be reached."
    if isinstance(error, FinThesisError):
        return str(error)
    return f"The answer was not what was expected: {error}"


def _read(exchange: Exchange, section: str, found: list[Item]) -> store.Fetched:
    fetched = store.Fetched()
    seen: set[str] = set()
    for item in found:
        try:
            row = exchange.parse(section, item)
            if row is None:
                continue
            symbol = str(row["symbol"])
            if symbol in seen:
                fetched.unreadable.add(symbol)
                continue
            row |= {
                "exchange": exchange.name,
                "section": section,
                "everything": dump(exchange.stable(section, item.raw)),
                "source": "exchange",
            }
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            found_names = (text(item.raw.get(key)) for key in exchange.keys)
            if symbol := next((name for name in found_names if name), None):
                fetched.unreadable.add(symbol)
            else:
                fetched.unnamed += 1
            continue
        seen.add(symbol)
        fetched.rows.append(row)
    return fetched


async def _fetch(api: Api, fetch: Fetch) -> list[Item] | Exception:
    try:
        return await fetch(api)
    except (httpx.HTTPError, FinThesisError, ValueError, KeyError, TypeError, IndexError) as error:
        return error


async def _exchange(
    exchange: Exchange,
    data_root: Path,
    settings: HttpSettings,
    transport: httpx.AsyncBaseTransport | None,
    clock: Callable[[], int],
    pace: float | None,
) -> ExchangeResult:
    started = time.monotonic()
    result = ExchangeResult(exchange.name)
    path = store.path_of(data_root, exchange.name)
    try:
        lock = acquire_file_lock(path.with_name(f".{exchange.name}.lock"))
    except OwnershipConflictError:
        result.message = "This exchange is already being refreshed."
        return result
    try:
        rows = store.read_rows(path)
        async with open_configured_http_client(
            settings, requests_per_second=pace or exchange.requests_per_second, transport=transport
        ) as http:
            api = Api(http)
            try:
                sections = await exchange.sections(api)
            except (httpx.HTTPError, FinThesisError, ValueError, KeyError, TypeError) as error:
                result.message = _why(error)
                return result
            answers = [(name, await _fetch(api, fetch)) for name, fetch in sections.items()]
        now = clock()
        for section, answer in answers:
            if isinstance(answer, Exception):
                result.sections.append(SectionResult(section, False, message=_why(answer)))
                continue
            fetched = _read(exchange, section, answer)
            _count(result, section, fetched, store.merge(rows, section, fetched, now))
        if rows:
            previous = store.read_meta(path)
            succeeded = any(section.ok for section in result.sections)
            store.write(
                path,
                rows,
                {
                    "updated": store.stamp(now) if succeeded else previous.get("updated"),
                    "failed": {s.section: s.message for s in result.sections if not s.ok},
                },
            )
    except (OSError, pl.exceptions.PolarsError) as error:
        result.message = f"The list could not be saved or read: {error}"
    finally:
        lock.close()
        result.seconds = time.monotonic() - started
    return result


async def _through_ccxt(
    name: str,
    paths: ProjectPaths | None,
    data_root: Path,
    clock: Callable[[], int],
    limit: float,
) -> ExchangeResult:
    started = time.monotonic()
    result = ExchangeResult(name)
    path = store.path_of(data_root, name)
    try:
        lock = acquire_file_lock(path.with_name(f".{name}.lock"))
    except OwnershipConflictError:
        result.message = "This exchange is already being refreshed."
        return result
    try:
        saved = store.chosen(data_root)
        found = through_ccxt.installation(paths, saved.environment) if paths else None
        if paths is None or found is None:
            result.message = "CCXT is not installed."
            return result
        rows = store.read_rows(path)
        previous = store.read_meta(path)
        # The lease keeps package changes away while the worker runs.
        with selection.lease(paths, found.environment) as (python, lease):
            answered = await through_ccxt.run(python, lease, name, limit=limit)
        now = clock()
        answer = through_ccxt.read(name, answered, now)
        waiting = {k: int(str(v)) for k, v in obj(previous.get("missing")).items()}
        known = (str(row["section"]) for row in rows)
        sections = dict.fromkeys((*answer.rows, *answer.unreadable, *known))
        for section in sections:
            fetched = store.Fetched(
                [dict(row) for row in answer.rows.get(section, [])],
                answer.unreadable.get(section, set()),
                answer.unnamed,
            )
            merged = store.merge(
                rows,
                section,
                fetched,
                now,
                waiting=waiting,
                live=through_ccxt.LIVE.get(name, frozenset()),
            )
            _count(result, section, fetched, merged)
        if rows:
            succeeded = any(section.ok for section in result.sections)
            store.write(
                path,
                rows,
                {
                    "updated": store.stamp(now) if succeeded else previous.get("updated"),
                    "failed": {s.section: s.message for s in result.sections if not s.ok},
                    "label": answer.label,
                    "missing": waiting,
                },
            )
        else:
            result.message = "CCXT answered with no instruments."
    except FinThesisError as error:
        result.message = str(error)
    except (OSError, ValueError, pl.exceptions.PolarsError) as error:
        result.message = f"The list could not be saved or read: {error}"
    finally:
        lock.close()
        result.seconds = time.monotonic() - started
    return result


def _count(
    result: ExchangeResult, section: str, fetched: store.Fetched, merged: store.Merged
) -> None:
    result.sections.append(
        SectionResult(
            section,
            not merged.suspicious,
            count=len(fetched.rows),
            added=merged.added,
            changed=merged.changed,
            gone=merged.gone,
            skipped=len(fetched.unreadable) + fetched.unnamed,
            message=merged.suspicious,
        )
    )
    if not merged.suspicious:
        for row in fetched.rows:
            kind = str(row["type"])
            result.types[kind] = result.types.get(kind, 0) + 1


async def refresh(
    data_root: Path,
    exchanges: Sequence[str] = (),
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    done: Callable[[ExchangeResult], None] | None = None,
    clock: Callable[[], int] = time.time_ns,
    pace: float | None = None,
    paths: ProjectPaths | None = None,
    ccxt_timeout: float = through_ccxt.TIMEOUT,
) -> list[ExchangeResult]:
    """Refresh each chosen exchange, reporting each as it finishes."""
    turn = asyncio.Semaphore(through_ccxt.AT_ONCE)

    async def one(name: str) -> ExchangeResult:
        if name in ADAPTERS:
            result = await _exchange(
                ADAPTERS[name], data_root, settings or HttpSettings(), transport, clock, pace
            )
        else:
            async with turn:
                result = await _through_ccxt(name, paths, data_root, clock, ccxt_timeout)
        if done:
            done(result)
        return result

    chosen = names(exchanges, data_root, paths)
    # Naming an exchange adds it to the list.
    if added := [name for name in chosen if name not in ADAPTERS]:
        store.choose(data_root, add=added)
    return list(await asyncio.gather(*(one(name) for name in chosen)))


__all__ = ["ExchangeResult", "Row", "SectionResult", "names", "refresh"]
