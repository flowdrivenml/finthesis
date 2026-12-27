"""Refresh the list from the exchanges. Only ever called when the user asks."""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import polars as pl

from forge.instruments import store
from forge.instruments.exchanges import ADAPTERS
from forge.instruments.exchanges.base import Api, Exchange, Fetch
from forge.instruments.model import Item, Row
from forge.instruments.values import dump, text
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import open_configured_http_client
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock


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


def names(exchanges: Sequence[str]) -> list[str]:
    """The chosen exchanges, or every exchange."""
    unknown = sorted(set(exchanges) - set(ADAPTERS))
    if unknown:
        raise FinThesisError(
            f"Unknown exchange: {', '.join(unknown)}. Choose from {', '.join(ADAPTERS)}."
        )
    return list(dict.fromkeys(exchanges)) or list(ADAPTERS)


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
            merged = store.merge(rows, section, fetched, now)
            skipped = len(fetched.unreadable) + fetched.unnamed
            result.sections.append(
                SectionResult(
                    section,
                    not merged.suspicious,
                    count=len(fetched.rows),
                    added=merged.added,
                    changed=merged.changed,
                    gone=merged.gone,
                    skipped=skipped,
                    message=merged.suspicious,
                )
            )
            if not merged.suspicious:
                for row in fetched.rows:
                    kind = str(row["type"])
                    result.types[kind] = result.types.get(kind, 0) + 1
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


async def refresh(
    data_root: Path,
    exchanges: Sequence[str] = (),
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    done: Callable[[ExchangeResult], None] | None = None,
    clock: Callable[[], int] = time.time_ns,
    pace: float | None = None,
) -> list[ExchangeResult]:
    """Refresh each chosen exchange, reporting each as it finishes."""

    async def one(name: str) -> ExchangeResult:
        result = await _exchange(
            ADAPTERS[name], data_root, settings or HttpSettings(), transport, clock, pace
        )
        if done:
            done(result)
        return result

    chosen = names(exchanges)
    return list(await asyncio.gather(*(one(name) for name in chosen)))


__all__ = ["ExchangeResult", "Row", "SectionResult", "names", "refresh"]
