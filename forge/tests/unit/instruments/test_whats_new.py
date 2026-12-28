"""What's new, from the history alone."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from forge.instruments.browse import Saved, Wanted
from forge.instruments.refresh import refresh
from forge.instruments.whats_new import News, Period, whats_new
from forge.shared.paths import ProjectPaths

from .fake_ccxt import FakeCcxt, market

DAY = 86_400 * 10**9
START = 1_800_000_000 * 10**9


def when(days: float) -> datetime:
    return datetime.fromtimestamp((START + days * DAY) / 1e9, UTC)


def option(number: int, expiry_day: int = 90, **changes: object) -> dict[str, object]:
    return market(
        f"BTC/USDT-{expiry_day}-{number}",
        "option",
        strike=str(number),
        optionType="call",
        expiry=str((START + expiry_day * DAY) // 10**6),
        **changes,
    )


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    return ProjectPaths(tmp_path.resolve(), tmp_path.resolve() / "data")


@pytest.fixture
def fake(paths: ProjectPaths) -> FakeCcxt:
    return FakeCcxt(paths)


def get(paths: ProjectPaths, day: float) -> None:
    results = asyncio.run(
        refresh(paths.data_root, ["kraken"], paths=paths, clock=lambda: START + int(day * DAY))
    )
    assert results[0].ok, results[0]


def news(
    paths: ProjectPaths, day: float, period: Period = "30", wanted: Wanted | None = None
) -> News:
    return whats_new(Saved(paths.data_root).snapshot(), wanted or Wanted(), period, when(day))


def test_the_first_refresh_is_the_starting_point(paths: ProjectPaths, fake: FakeCcxt) -> None:
    fake.answer("kraken", market("BTC/USDT"), market("OLD/USDT", active=False), option(1))
    get(paths, 0)
    for period in ("last", "7", "30"):
        found = news(paths, 0, period)
        assert (found.new_total, found.gone_total, found.changed_total) == (0, 0, 0)
    assert found.since == {"kraken": when(0)}


def test_new_gone_and_changed(paths: ProjectPaths, fake: FakeCcxt) -> None:
    keep, leaves = market("BTC/USDT"), market("ETH/USDT")
    fake.answer("kraken", keep, leaves, option(1, 5), option(2, 5))
    get(paths, 0)
    finer = market("BTC/USDT", precision={"price": "0.001", "amount": "0.000000000000000001"})
    fake.answer("kraken", finer, market("SOL/USDT"), option(1, 5), option(2, 5), option(3))
    get(paths, 1)
    # Missed again an hour later, so delisted now; the dated options have expired.
    fake.answer("kraken", finer, market("SOL/USDT"), option(3), option(4))
    get(paths, 10)
    fake.answer("kraken", finer, market("SOL/USDT", active=False), option(3), option(4))
    get(paths, 11)

    found = news(paths, 11)
    assert {(e.name, e.options) for e in found.new} == {
        ("SOL/USDT", None),
        (f"BTC options expiring {when(90):%-d %b %Y}", 2),
    }
    assert found.new_total == 2
    assert [(e.name, e.options, e.status) for e in found.gone] == [
        (f"BTC options expiring {when(5):%-d %b %Y}", 2, "expired"),
        ("ETH/USDT", None, "delisted"),
    ]
    assert [(c.name, c.label, c.before, c.after) for c in found.changed] == [
        ("SOL/USDT", "Status", "trading", "paused"),
        ("BTC/USDT", "Price step", "0.01", "0.001"),
    ]
    assert [c.when for c in found.changed] == [when(11), when(1)]

    last = news(paths, 11, "last")
    assert (last.new_total, last.gone_total, last.changed_total) == (0, 0, 1)
    week = news(paths, 11, "7")
    assert [c.label for c in week.changed] == ["Status"]

    only = news(paths, 11, wanted=Wanted(search="sol"))
    assert [e.name for e in only.new] == ["SOL/USDT"]
    assert only.gone_total == 0 and only.changed_total == 1
    delisted = news(paths, 11, wanted=Wanted(status="delisted"))
    assert [e.name for e in delisted.gone] == ["ETH/USDT"]
    assert delisted.new_total == 0


def test_nothing_saved(paths: ProjectPaths) -> None:
    found = news(paths, 0)
    assert found.since == {} and found.new_total == 0
