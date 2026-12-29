"""Published snapshots are atomic, retained, and protected from later mutation."""

from uuid import uuid4

import pytest

from forge.markets.models import MarketDataError
from forge.markets.ranking.policy import RankingPolicy
from forge.markets.ranking.service import build
from forge.shared.database.sqlite import AsyncConnection, TupleRow

pytestmark = [pytest.mark.database, pytest.mark.integration]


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
