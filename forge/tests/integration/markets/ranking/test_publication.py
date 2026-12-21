"""Published snapshots are atomic, retained, and protected from later mutation."""

import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from forge.markets.models import Instrument, MarketDataError, Observation
from forge.markets.ranking.historical import turnover_entry_issue, turnover_evidence
from forge.markets.ranking.policy import RankingPolicy
from forge.markets.ranking.service import build, show
from forge.markets.repository import save_instrument, save_observation
from forge.shared.database.sqlite import AsyncConnection, TupleRow

pytestmark = [pytest.mark.database, pytest.mark.integration]


@pytest.mark.asyncio
async def test_snapshot_publication_is_immutable_and_inputs_retained(
    database: AsyncConnection[TupleRow],
) -> None:
    now = datetime.now(UTC)
    symbol = "RANK_" + uuid4().hex
    instrument = Instrument(
        exchange="bybit", market="spot", symbol=symbol, base="BTC", quote="USDT"
    )
    identity = await save_instrument(database, instrument, now)
    cur = await database.execute(
        "INSERT INTO catalog_metric_refreshes(scope_json,status,completed_at) VALUES('{}','complete',utc_now()) RETURNING id"
    )
    row = await cur.fetchone()
    assert row is not None
    observation = await save_observation(
        database,
        row[0],
        identity,
        Observation(
            instrument=instrument,
            fetched_at=now,
            window_start=now - timedelta(hours=24),
            window_end=now,
            window_basis="fetch_time",
            turnover=Decimal(10),
            turnover_unit="USDT",
            raw={},
        ),
    )
    snapshot = await build(
        database, "test", RankingPolicy(instruments=[instrument.reference]), now=now
    )
    original = await show(database, snapshot)
    # The policy and observation existed at `now`; the publication did not.
    header, entries, status = await turnover_evidence(
        database,
        "test",
        None,
        now,
        [instrument.reference],
        ex_post=False,
    )
    assert header is not None and header["id"] == snapshot and header["published_at"] > now
    assert not entries and "postdates" in status

    cutoff = datetime.now(UTC)
    header, entries, status = await turnover_evidence(
        database,
        "test",
        None,
        cutoff,
        [instrument.reference, "bybit.spot.MISSING"],
        ex_post=False,
    )
    assert status == "historical"
    assert header is not None and header["id"] == snapshot
    assert len(entries) == 1 and entries[0]["position"] == 1
    assert turnover_entry_issue(entries[0], header, cutoff, ex_post=False) is None
    stale = cutoff + timedelta(hours=2)
    _, entries, status = await turnover_evidence(
        database,
        "test",
        snapshot,
        stale,
        [instrument.reference],
        ex_post=False,
    )
    assert not entries and "stale" in status

    header, entries, status = await turnover_evidence(
        database,
        "test",
        snapshot,
        now - timedelta(days=3),
        [instrument.reference],
        ex_post=True,
    )
    assert status == "ex_post"
    assert (
        header is not None and turnover_entry_issue(entries[0], header, now, ex_post=True) is None
    )
    _, entries, status = await turnover_evidence(
        database,
        "test",
        uuid4(),
        cutoff,
        [instrument.reference],
        ex_post=False,
    )
    assert not entries and "unavailable in the selected registry" in status

    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction():
            await database.execute(
                "UPDATE ranking_snapshots SET policy_name='changed' WHERE id=?", (snapshot,)
            )
    assert (await show(database, snapshot)) == original
    assert original["snapshot"] is not None

    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction():
            await database.execute(
                "UPDATE catalog_metric_observations SET turnover=99 WHERE id=?", (observation,)
            )
    assert await show(database, snapshot) == original


@pytest.mark.asyncio
async def test_rejected_ranking_never_leaves_a_snapshot(
    database: AsyncConnection[TupleRow],
) -> None:
    name = "reject_" + uuid4().hex
    with pytest.raises(MarketDataError, match="missing from the catalogue"):
        await build(
            database, name, RankingPolicy(instruments=["bybit.spot.MISSING_" + uuid4().hex])
        )
    cur = await database.execute(
        "SELECT count(*) FROM ranking_snapshots WHERE policy_name=?", (name,)
    )
    assert await cur.fetchone() == (0,)
