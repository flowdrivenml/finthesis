"""For which days a dataset has data, and which days are missing.

A day is called missing only when that can be known: the source gives one file for
each period, and a period between two that are here is not. It is not missing when
the market was closed, when the source said it has nothing, or when the user deleted
it. Everything is read from ``dataset.json``; no data file is opened.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any, cast

from .store import Dataset, File

# The first and last day of a run, both included, as day numbers (date.toordinal).
type Run = tuple[int, int]

DAY = 86_400 * 10**9
EPOCH = date(1970, 1, 1).toordinal()
# How downloaders name a period: a day, a month, or a first and a last day.
_KEY = re.compile(
    r"(?P<first>\d{4}-\d\d(?:-\d\d)?)(?:_(?P<last>\d{4}-\d\d-\d\d))?(?:-p\d+)?", re.ASCII
)
# Days the whole US stock market was closed besides weekends and holidays.
_US_CLOSED = {date(2018, 12, 5), date(2025, 1, 9)}


def merged(runs: Iterable[Run]) -> list[Run]:
    found: list[Run] = []
    for first, last in sorted(runs):
        if found and first <= found[-1][1] + 1:
            found[-1] = (found[-1][0], max(found[-1][1], last))
        else:
            found.append((first, last))
    return found


def without(runs: Iterable[Run], gone: Iterable[Run]) -> list[Run]:
    """The days of ``runs`` that are not in ``gone``."""
    left = merged(runs)
    for first, last in merged(gone):
        left = [
            piece
            for a, b in left
            for piece in ((a, min(b, first - 1)), (max(a, last + 1), b))
            if piece[0] <= piece[1]
        ]
    return left


def common(one: Iterable[Run], other: Iterable[Run]) -> list[Run]:
    one = merged(one)
    return without(one, without(one, other))


def count(runs: Iterable[Run]) -> int:
    return sum(last - first + 1 for first, last in merged(runs))


def day_of(ns: int) -> int:
    return EPOCH + ns // DAY


def dates(runs: Iterable[Run]) -> list[tuple[date, date]]:
    return [(date.fromordinal(a), date.fromordinal(b)) for a, b in runs]


def run(first: date | str, last: date | str) -> Run:
    a = first if isinstance(first, date) else date.fromisoformat(first)
    b = last if isinstance(last, date) else date.fromisoformat(last)
    return a.toordinal(), b.toordinal()


def extra(file: File, name: str) -> Any:
    return (file.model_extra or {}).get(name)


def _named(file: File) -> Run | None:
    """The period a downloader wrote down for a file."""
    key = extra(file, "key")
    found = _KEY.fullmatch(key) if isinstance(key, str) else None
    if not found:
        return None
    try:
        if len(found["first"]) == 7:
            start = date.fromisoformat(found["first"] + "-01")
            return run(start, (start + timedelta(days=32)).replace(day=1) - timedelta(days=1))
        return run(found["first"], found["last"] or found["first"])
    except ValueError:
        return None


def touched(file: File) -> Run | None:
    """Every day a file has something of, or None when its dates are unknown."""
    if named := _named(file):
        return named
    if file.start_time is None or file.end_time is None:
        return None
    return day_of(file.start_time), day_of(file.end_time)


def _whole(files: Iterable[File]) -> list[Run]:
    """The days that are here from beginning to end. A source's day may start at
    another hour than ours, so that one of our days needs two of its files."""
    spans: list[list[int]] = []
    for start, end in sorted((f.start_time or 0, f.end_time or 0) for f in files):
        if spans and start <= spans[-1][1] + 1:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    found = [(EPOCH - (-start // DAY), EPOCH + (end + 1) // DAY - 1) for start, end in spans]
    return [each for each in found if each[0] <= each[1]]


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(year, f // 31, f % 31 + 1)


@lru_cache(maxsize=64)
def us_holidays(year: int) -> frozenset[date]:
    """When US stock exchanges are closed for a whole day."""

    def nth(month: int, weekday: int, number: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (number - 1))

    def observed(day: date) -> date | None:
        if day.weekday() == 6:
            return day + timedelta(days=1)
        # A New Year's Day on a Saturday is not moved into the old year.
        if day.weekday() == 5:
            return None if day.month == 1 else day - timedelta(days=1)
        return day

    last_monday = date(year, 5, 31) - timedelta(days=date(year, 5, 31).weekday())
    days = [
        observed(date(year, 1, 1)),
        nth(1, 0, 3),
        nth(2, 0, 3),
        _easter(year) - timedelta(days=2),
        last_monday,
        observed(date(year, 6, 19)) if year >= 2022 else None,
        observed(date(year, 7, 4)),
        nth(9, 0, 1),
        nth(11, 3, 4),
        observed(date(year, 12, 25)),
    ]
    return frozenset(day for day in days if day) | {d for d in _US_CLOSED if d.year == year}


def us_closed(day: int) -> bool:
    value = date.fromordinal(day)
    return value.weekday() > 4 or value in us_holidays(value.year)


def _closed(runs: Iterable[Run]) -> list[Run]:
    return [(day, day) for a, b in runs for day in range(a, b + 1) if us_closed(day)]


@dataclass(frozen=True)
class Nothing:
    """Days the source said it has nothing for, when it was asked on ``asked``."""

    first: int
    last: int
    asked: date


@dataclass(frozen=True)
class Coverage:
    # The days that are here. Empty when no file says its dates.
    days: list[Run]
    # Whether a missing day would be noticed at all.
    known: bool
    # Whether ``days`` counts exact days, and not only the ends of longer files.
    exact: bool
    missing: list[Run] = field(default_factory=list[Run])
    nothing: list[Nothing] = field(default_factory=list[Nothing])
    deleted: list[Run] = field(default_factory=list[Run])
    # How many of ``days`` the market was open on.
    open_days: int = 0


def noted(dataset: Dataset, name: str) -> list[dict[str, str]]:
    """Runs of days written in dataset.json, leaving out what is not one."""
    found = (dataset.model_extra or {}).get(name)
    if not isinstance(found, list):
        return []
    good: list[dict[str, str]] = []
    for item in cast("list[Any]", found):
        try:
            run(item["first"], item["last"])
        except (KeyError, TypeError, ValueError):
            continue
        good.append(item)
    return good


def stated(dataset: Dataset) -> Run | None:
    """The dates the user gave for their own files."""
    said = (dataset.model_extra or {}).get("dates")
    try:
        first, last = run(said["first"], said["last"])  # type: ignore[index]
    except (KeyError, TypeError, ValueError):
        return None
    return (first, last) if first <= last else None


def is_us_stock(dataset: Dataset) -> bool:
    return bool(dataset.markets) and all(m.instrument in ("stock", "etf") for m in dataset.markets)


def one_file_each_period(dataset: Dataset) -> bool:
    """Whether a period without a file means something: the files were downloaded,
    and each says for which period the source gave it."""
    if dataset.kind != "raw":
        return False
    if any(m.instrument in ("index", "forex", "other") for m in dataset.markets):
        return False  # We do not know when those markets are closed.
    if is_us_stock(dataset) and dataset.source != "alpaca":
        return False
    return all(
        _named(file) is not None
        or (extra(file, "url") and None not in (file.start_time, file.end_time))
        for file in dataset.latest.files
    )


def coverage(dataset: Dataset) -> Coverage:
    files = dataset.latest.files
    known = bool(files) and one_file_each_period(dataset)
    timed = [f for f in files if None not in (f.start_time, f.end_time)]
    if known and len(timed) == len(files):
        # A single file whose day starts at another hour holds no whole day of ours.
        days = _whole(files) or merged(r for f in files if (r := touched(f)))
    else:
        days = merged(r for f in files if (r := touched(f)))
    exact = known or (
        bool(files) and all((r := touched(f)) is not None and r[0] == r[1] for f in files)
    )
    if not days and (own := stated(dataset)):
        days = [own]
    deleted = without(((run(d["first"], d["last"])) for d in noted(dataset, "deleted")), days)
    if not known or not days:
        return Coverage(days, False, exact, deleted=deleted, open_days=count(days))
    between = without([(days[0][0], days[-1][1])], days)
    stock = is_us_stock(dataset)
    if stock:
        between = without(between, _closed(between))
    between = without(between, deleted)
    nothing: list[Nothing] = []
    for item in noted(dataset, "nothing"):
        try:
            asked = date.fromisoformat(item["asked"])
        except (KeyError, TypeError, ValueError):
            continue
        for a, b in common(between, [run(item["first"], item["last"])]):
            nothing.append(Nothing(a, b, asked))
        between = without(between, [run(item["first"], item["last"])])
    return Coverage(
        days,
        True,
        True,
        between,
        nothing,
        deleted,
        count(days) - (count(_closed(days)) if stock else 0),
    )


def note(found: list[dict[str, str]], runs: Iterable[Run], **more: str) -> list[dict[str, str]]:
    """The noted runs with these days added; what was said of them before is replaced."""
    runs = merged(runs)
    kept = [
        {**item, "first": str(a), "last": str(b)}
        for item in found
        for a, b in dates(without([run(item["first"], item["last"])], runs))
    ]
    kept += [{"first": str(a), "last": str(b), **more} for a, b in dates(runs)]
    return sorted(kept, key=lambda item: item["first"])


def today() -> date:
    return datetime.now(UTC).date()
