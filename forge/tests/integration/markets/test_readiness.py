"""Registry-local freshness and provider request boundaries with real transactions."""

from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from forge.markets.readiness import ensure_metadata, scope_status
from forge.markets.service import collect
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import DatabaseError, database_connection, pinned_registry
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.http.rate_limit import RequestRateLimiter
from forge.tests.integration.markets.conftest import CollectionScope

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


async def test_resumes_only_incomplete_scopes(
    collection_scope: CollectionScope, tmp_path: Path
) -> None:
    requests: list[str] = []

    def response(req: httpx.Request) -> httpx.Response:
        requests.append(req.url.host)
        if req.url.host == "api.bybit.com":
            return httpx.Response(
                200,
                json={
                    "retCode": 1 if len(requests) <= 2 else 0,
                    "result": {"category": "spot", "list": []},
                },
            )
        assert req.url.host == "api.binance.com"
        return httpx.Response(
            200,
            json={
                "symbols": [
                    {
                        "symbol": f"T{i}USDT",
                        "baseAsset": f"T{i}",
                        "quoteAsset": "USDT",
                        "status": "TRADING",
                        "filters": [
                            {"filterType": "LOT_SIZE", "stepSize": "0.1"},
                            {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                        ],
                    }
                    for i in range(260)
                ]
            },
        )

    dsn = collection_scope.dsn

    async def ensure() -> dict[str, object]:
        return await ensure_metadata(
            dsn,
            HttpSettings(),
            exchanges=["bybit", "binance"],
            markets=["spot"],
            transport=httpx.MockTransport(response),
        )

    assert all(s.state == "missing" for s in await scope_status(dsn))
    assert (await ensure())["status"] == "partial"
    statuses = await scope_status(dsn)
    assert statuses[0].state == "complete" and statuses[0].collected == 260
    failure = next(s for s in statuses if s.exchange == "bybit" and s.market == "spot")
    assert failure.state == "failed" and failure.error
    assert (await ensure())["cached"] == ["binance.spot"]
    assert (await ensure())["cached"] == ["binance.spot", "bybit.spot"]
    assert requests.count("api.binance.com") == 1 and requests.count("api.bybit.com") == 2

    async with database_connection(dsn) as c:
        await c.execute(
            "DELETE FROM catalog_instrument_sync_members WHERE instrument_id=(SELECT MIN(instrument_id) FROM catalog_instrument_sync_members)"
        )
    assert (await scope_status(dsn))[0].state == "missing"
    assert (await ensure())["cached"] == ["bybit.spot"]
    async with database_connection(dsn) as c:
        await c.execute(
            """UPDATE catalog_instrument_syncs SET source_outcomes=json_set(source_outcomes,'$[0].completed_at','2020-01-01T00:00:00+00:00') WHERE id=(SELECT MAX(id) FROM catalog_instrument_syncs)"""
        )
    assert (await scope_status(dsn))[0].state == "stale"
    assert (await ensure())["cached"] == ["bybit.spot"]
    assert requests.count("api.binance.com") == 3

    with pinned_registry(str(uuid4())), pytest.raises(DatabaseError):
        await ensure()
    new = str(tmp_path / "finthesis_test.sqlite3")
    migrate_testing_database(dsn=new)
    assert all(s.state == "missing" for s in await scope_status(new))


async def test_okx_product_responses_shared_only_in_single_collection(
    collection_scope: CollectionScope, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []

    async def no_wait(self: RequestRateLimiter) -> None:
        pass

    monkeypatch.setattr(RequestRateLimiter, "wait", no_wait)

    def response(req: httpx.Request) -> httpx.Response:
        requests.append(req.url.params["instType"])
        return httpx.Response(200, json={"code": "0", "data": []})

    for metadata in [True, False, True]:
        result = await collect(
            collection_scope.dsn,
            HttpSettings(),
            metadata=metadata,
            exchanges=["okx"],
            markets=["linear", "inverse"],
            transport=httpx.MockTransport(response),
        )
        assert result["status"] == "complete"
    assert requests == ["SWAP", "FUTURES"] * 3
    assert (
        sum(s.statistics_state == "complete" for s in await scope_status(collection_scope.dsn)) == 2
    )


async def test_python_scope_is_not_reused_after_registry_replacement(
    collection_scope: CollectionScope,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from collections.abc import AsyncIterator

    from forge.markets.models import Market
    from forge.markets.providers.public import PublicProvider
    from forge.workflows import WorkflowError, Workflows

    calls: list[str] = []

    async def pages(
        self: PublicProvider, market: Market, *, metadata: bool
    ) -> AsyncIterator[list[dict[str, object]]]:
        assert metadata
        calls.append(f"{self.exchange}.{market}")
        yield []

    monkeypatch.setattr(PublicProvider, "pages", pages)
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "forge" / "pyproject.toml").write_text('[project]\nname="finthesis"\n')
    (root / "engine").mkdir()
    api = Workflows.open(project_root=root, testing=True)
    assert await api.instruments(exchange="bybit", market="linear") == ()
    assert all(s.state == "missing" for s in await api.readiness())
    assert calls == []
    assert (await api.sync(exchange="bybit", market="linear"))["status"] == "complete"
    assert (await api.sync(exchange="bybit", market="linear"))["cached"] == ["bybit.linear"]
    assert calls == ["bybit.linear"]

    # Replace only the isolated test registry. The original workspace pin must
    # fail closed before any request, and the new registry must start empty.
    original = Path(collection_scope.dsn)
    assert original.parent.parent == tmp_path.parent
    replacement = tmp_path / "finthesis_test.sqlite3"
    migrate_testing_database(dsn=str(replacement))
    replacement.replace(original)
    with pytest.raises(WorkflowError, match="identity changed"):
        await api.sync(exchange="bybit", market="linear")
    fresh = Workflows.open(project_root=root, testing=True)
    assert all(s.state == "missing" for s in await fresh.readiness())
    assert calls == ["bybit.linear"]
