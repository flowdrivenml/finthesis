"""Committed scope fixtures for collectors which own independent connections."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import pytest_asyncio

from forge.shared.database.testing import testing_connection as connect_test
from forge.shared.database.testing import testing_dsn as load_test_dsn

ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class CollectionScope:
    dsn: str = field(repr=False)
    symbol: str


@pytest_asyncio.fixture
async def collection_scope() -> AsyncIterator[CollectionScope]:
    scope = CollectionScope(load_test_dsn(ROOT), "COLLECT_" + uuid4().hex)
    try:
        yield scope
    finally:
        async with connect_test(scope.dsn) as c, c.transaction():
            cur = await c.execute(
                "SELECT id FROM catalog_metric_refreshes WHERE scope_json->>'symbol'=?",
                (scope.symbol,),
            )
            refreshes = [r[0] for r in await cur.fetchall()]
            await c.execute(
                "DELETE FROM catalog_instrument_metrics WHERE instrument_id IN (SELECT id FROM catalog_instruments WHERE symbol=?)",
                (scope.symbol,),
            )
            await c.execute(
                "DELETE FROM catalog_metric_observations WHERE refresh_id IN (SELECT value FROM json_each(?))",
                (refreshes,),
            )
            await c.execute(
                "DELETE FROM catalog_instrument_api_raw WHERE instrument_id IN (SELECT id FROM catalog_instruments WHERE symbol=?)",
                (scope.symbol,),
            )
            await c.execute(
                "DELETE FROM catalog_instrument_specs WHERE instrument_id IN (SELECT id FROM catalog_instruments WHERE symbol=?)",
                (scope.symbol,),
            )
            await c.execute("DELETE FROM catalog_instruments WHERE symbol=?", (scope.symbol,))
            await c.execute(
                "DELETE FROM catalog_metric_refreshes WHERE id IN (SELECT value FROM json_each(?))",
                (refreshes,),
            )
            await c.execute(
                "DELETE FROM catalog_instrument_syncs WHERE scope_json->>'symbol'=?",
                (scope.symbol,),
            )
