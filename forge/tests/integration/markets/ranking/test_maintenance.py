"""Isolated fixture publications exercise cleanup without deleting user ranking history."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from forge.historical.normalization.batch import ranking_positions
from forge.markets.models import Instrument, Observation
from forge.markets.ranking.service import find_latest_snapshot, latest_snapshot
from forge.markets.repository import json_value, save_instrument, save_observation
from forge.shared.database.sqlite import AsyncConnection, TupleRow

ROOT = Path(__file__).resolve().parents[5]
pytestmark = [pytest.mark.integration, pytest.mark.database]


async def seed(
    c: AsyncConnection[TupleRow],
    policy: str,
    *,
    now: datetime | None = None,
    published: bool = True,
) -> tuple[UUID, int, int, int]:
    now = now or datetime(2001, 1, 1, tzinfo=UTC)
    instrument = Instrument(
        exchange="bybit",
        market="spot",
        symbol="MAINT_" + uuid4().hex,
        base="BTC",
        quote="USDT",
        tick_size=Decimal("0.1"),
    )
    identity = await save_instrument(c, instrument, now)
    cur = await c.execute(
        "INSERT INTO catalog_metric_refreshes(scope_json,status,completed_at) VALUES('{}','complete',utc_now()) RETURNING id"
    )
    row = await cur.fetchone()
    assert row is not None
    observation = await save_observation(
        c,
        row[0],
        identity,
        Observation(
            instrument=instrument,
            fetched_at=now,
            window_start=now - timedelta(hours=24),
            window_end=now,
            window_basis="fetch_time",
            turnover=Decimal(1),
            turnover_unit="USDT",
            raw={},
            interpretation={
                "activity_scope": "exchange_local",
                "base_volume_scope": "exchange_local",
            },
        ),
    )
    snapshot = uuid4()
    await c.execute(
        """INSERT INTO ranking_snapshots(id,policy_name,policy_json,policy_sha256,algorithm_version,
        comparison_currency,comparison_basis,created_at,status,partial_universe,universe_count,included_count)
        VALUES(?,?,?,?,'maintenance-fixture','USD','{}',?,'draft',true,1,1)""",
        (snapshot, policy, json_value({"metric": "turnover_24h"}), "a" * 64, now),
    )
    cur = await c.execute(
        """INSERT INTO ranking_conversions(snapshot_id,evidence_sha256,method,source_currency,
        comparison_currency,target_exchange,rate,numerator,denominator,evidence_json)
        VALUES(?,?,'direct','USDT','USD','bybit',1,'1','1','{}') RETURNING id""",
        (snapshot, "b" * 64),
    )
    row = await cur.fetchone()
    assert row is not None
    conversion = int(row[0])
    await c.execute(
        "INSERT INTO ranking_conversion_inputs(conversion_id,observation_id,leg_index) VALUES(?,?,0)",
        (conversion, observation),
    )
    await c.execute(
        """INSERT INTO ranking_entries(snapshot_id,instrument_id,instrument_reference,observation_id,
        position,score,conversion_id,native_turnover,native_unit) VALUES(?,?,?,?,1,1,?,1,'USDT')""",
        (snapshot, identity, instrument.reference, observation, conversion),
    )
    if published:
        await c.execute("UPDATE ranking_snapshots SET status='published' WHERE id=?", (snapshot,))
    return snapshot, identity, observation, conversion


@pytest.mark.asyncio
async def test_name_lookup_shared_with_normalization_accepts_old_partial_and_ties(
    database: AsyncConnection[TupleRow], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pin the name argument for the turnover convenience loader to this isolated policy.
    policy = "maint_" + uuid4().hex
    first, _, _, _ = await seed(database, policy)
    second, identity, _, _ = await seed(database, policy)
    expected = max(first, second)
    assert await latest_snapshot(database, policy) == expected
    assert await find_latest_snapshot(database, policy) == expected

    async def lookup(c: AsyncConnection[TupleRow], name: str) -> UUID | None:
        assert name == "turnover"
        return await find_latest_snapshot(c, policy)

    monkeypatch.setattr("forge.historical.normalization.batch.find_latest_snapshot", lookup)
    snapshot, positions = await ranking_positions(database)
    assert snapshot == str(expected) and len(positions) == 1
    if expected == second:
        assert positions == {identity: 1}
