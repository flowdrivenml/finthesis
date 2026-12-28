"""Which days are here, which are missing, and when that cannot be known."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from forge.datastore import coverage
from forge.datastore.store import Dataset

DAY = coverage.DAY


def ns(day: str, hour: int = 0) -> int:
    moment = datetime.fromisoformat(day).replace(tzinfo=UTC, hour=hour)
    return int(moment.timestamp()) * 10**9


def file(first: str, days: int = 1, *, hour: int = 0, **more: Any) -> dict[str, Any]:
    start = ns(first, hour)
    return {
        "path": f"/x/{first}-{hour}.zip",
        "fingerprint": "sha256:" + "0" * 64,
        "bytes": 1,
        "start_time": start,
        "end_time": start + days * DAY - 1,
        "url": "https://example.com/x",
    } | more


def dataset(
    *files: dict[str, Any],
    kind: str = "raw",
    source: str = "binance",
    instrument: str = "spot",
    **more: Any,
) -> Dataset:
    made: dict[str, Any] = {"adapter": "a 1", "made_from": [{"name": "x", "version": 1}]}
    return Dataset.model_validate(
        {
            "kind": kind,
            "name": "x/y",
            "type": "trades",
            "format": "zip",
            "source": source,
            "markets": [{"id": "m", "symbol": "M", "instrument": instrument}],
            "versions": [
                {"version": 1, "created_at": "2026-01-01", "files": list(files)}
                | (made if kind == "canonical" else {})
            ],
        }
        | more
    )


def shown(runs: list[coverage.Run]) -> list[str]:
    return [f"{a} {b}" for a, b in coverage.dates(runs)]


def test_a_hole_between_two_days_is_missing_and_the_ends_are_not() -> None:
    found = coverage.coverage(
        dataset(*(file(f"2026-03-{d:02}") for d in (12, 13, 16, 17)), instrument="perpetual")
    )
    assert found.known and found.open_days == 4
    assert shown(found.missing) == ["2026-03-14 2026-03-15"]


def test_months() -> None:
    found = coverage.coverage(dataset(file("2026-01-01", 31), file("2026-03-01", 31)))
    assert shown(found.days) == ["2026-01-01 2026-01-31", "2026-03-01 2026-03-31"]
    assert shown(found.missing) == ["2026-02-01 2026-02-28"]
    named = dataset(
        file("2026-01-01", key="2026-01", start_time=None, end_time=None),
        file("2026-03-01", key="2026-03", start_time=None, end_time=None),
    )
    assert shown(coverage.coverage(named).missing) == ["2026-02-01 2026-02-28"]


def test_a_day_that_starts_at_another_hour_needs_two_files() -> None:
    late = [file(f"2026-03-{d:02}", hour=16) for d in (1, 2, 3)]
    assert shown(coverage.coverage(dataset(*late, source="okx")).days) == ["2026-03-02 2026-03-03"]
    # Without the middle file no day is whole, so its two days are touched only.
    alone = coverage.coverage(dataset(late[0], source="okx"))
    assert shown(alone.days) == ["2026-03-01 2026-03-02"]


def test_a_closed_market_is_not_a_missing_day() -> None:
    # Friday 2 January 2026, then Tuesday 6 January: only Monday was open between.
    days = [file("2026-01-02"), file("2026-01-06")]
    found = coverage.coverage(dataset(*days, source="alpaca", instrument="stock"))
    assert shown(found.missing) == ["2026-01-05 2026-01-05"]
    # A stock from a source whose calendar we do not know says nothing.
    assert not coverage.coverage(dataset(*days, source="other", instrument="stock")).known
    # A whole answer from the source covers its weekends, which are not counted.
    week = coverage.coverage(dataset(file("2026-01-05", 7), source="alpaca", instrument="stock"))
    assert week.open_days == 5 and not week.missing


@pytest.mark.parametrize(
    ("year", "days"),
    [
        (2026, "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25"),
        (2021, "01-01 01-18 02-15 04-02 05-31 07-05 09-06 11-25 12-24"),
        (2022, "01-17 02-21 04-15 05-30 06-20 07-04 09-05 11-24 12-26"),
        (2018, "01-01 01-15 02-19 03-30 05-28 07-04 09-03 11-22 12-05 12-25"),
    ],
)
def test_us_holidays(year: int, days: str) -> None:
    assert sorted(f"{d:%m-%d}" for d in coverage.us_holidays(year)) == days.split()


def test_a_day_the_source_does_not_have() -> None:
    nothing = [{"first": "2026-03-02", "last": "2026-03-02", "asked": "2026-04-01"}, "broken"]
    found = coverage.coverage(dataset(*(file(f"2026-03-{d:02}") for d in (1, 5)), nothing=nothing))
    assert shown(found.missing) == ["2026-03-03 2026-03-04"]
    ((first, asked),) = [(n.first, n.asked) for n in found.nothing]
    assert (date.fromordinal(first), asked) == (date(2026, 3, 2), date(2026, 4, 1))


def test_days_the_user_deleted_are_not_an_alarm_until_they_are_back() -> None:
    gone = [{"first": "2026-03-02", "last": "2026-03-03", "at": "2026-04-01"}]
    days = [file("2026-03-01"), file("2026-03-04")]
    found = coverage.coverage(dataset(*days, deleted=gone))
    assert not found.missing and shown(found.deleted) == ["2026-03-02 2026-03-03"]
    again = coverage.coverage(dataset(*days, file("2026-03-02"), deleted=gone))
    assert not again.missing and shown(again.deleted) == ["2026-03-03 2026-03-03"]


def test_what_cannot_be_known_is_not_claimed() -> None:
    # The user's own files, with a hole.
    own = coverage.coverage(dataset(file("2026-03-01", url=None), file("2026-03-05", url=None)))
    assert not own.known and not own.missing and own.exact and own.open_days == 2
    # One file for a long time: its ends say nothing about the days inside.
    long = coverage.coverage(dataset(file("2026-03-01", 20, url=None)))
    assert not long.exact
    undated = dataset(file("2026-03-01", start_time=None, end_time=None, url=None))
    assert coverage.coverage(undated).days == []
    said = dataset(
        file("2026-03-01", start_time=None, end_time=None, url=None),
        dates={"first": "2026-05-02", "last": "2026-05-31"},
    )
    assert shown(coverage.coverage(said).days) == ["2026-05-02 2026-05-31"]


def test_runs() -> None:
    a = coverage.run("2026-01-01", "2026-01-10")
    b = coverage.run("2026-01-04", "2026-01-05")
    assert coverage.count(coverage.without([a], [b])) == 8
    assert coverage.common([a], [b]) == [b]
    assert coverage.merged([b, a, (a[1] + 1, a[1] + 1)]) == [(a[0], a[1] + 1)]
    old = [{"first": "2026-01-01", "last": "2026-01-10", "asked": "2026-02-01"}]
    noted = coverage.note(old, [b], asked="2026-03-01")
    assert [(n["first"], n["last"], n["asked"][5:7]) for n in noted] == [
        ("2026-01-01", "2026-01-03", "02"),
        ("2026-01-04", "2026-01-05", "03"),
        ("2026-01-06", "2026-01-10", "02"),
    ]
    assert date.fromordinal(coverage.day_of(ns("2026-01-01"))) == date(2026, 1, 1)
    assert date.fromordinal(coverage.day_of(ns("2026-01-01") - 1)) == date(2026, 1, 1) - timedelta(
        days=1
    )
