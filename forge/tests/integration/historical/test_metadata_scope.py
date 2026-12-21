"""Scoped readiness runs against migrated disposable registries and local fixtures only."""

from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from forge.historical.archives.storage.acquire import root_key
from forge.historical.metadata import resolution, service
from forge.historical.metadata.policy import NAMESPACE
from forge.historical.metadata.scope import Connection, EnrichmentScope, Request, archives
from forge.historical.metadata.service import enrich, enrich_registry
from forge.markets.models import obj
from forge.markets.readiness import ensure_catalogue, ensure_metadata
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import (
    DatabaseError,
    database_connection,
    database_dsn,
    database_environment,
    pinned_registry,
)
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.tests.integration.metadata_fixture import BASE, BYBIT, DAY, archive, instrument

ROOT = Path(__file__).resolve().parents[4]

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


async def test_quickstart_scoped_readiness_and_evidence_reuse(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    dsn = database_dsn()
    settings = HttpSettings()
    async with database_connection(dsn) as c:
        ids = [
            await archive(c, paths, BYBIT, day=day, stream=stream)
            for day in range(3)
            for stream in ("trades", "order_book_l2")
        ]
        await archive(c, paths, ("binance", "spot", "spot", "instrument", "UNRELATED"))
    calls: list[str] = []

    def response(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.host)
        assert req.url.params["category"] == "linear"
        return httpx.Response(
            200,
            json={
                "retCode": 0,
                "result": {
                    "category": "linear",
                    "list": [
                        {
                            "symbol": base + "USDT",
                            "baseCoin": base,
                            "quoteCoin": "USDT",
                            "settleCoin": "USDT",
                            "status": "Trading",
                            "contractType": "LinearPerpetual",
                            "priceFilter": {"tickSize": "0.1"},
                            "lotSizeFilter": {"qtyStep": "0.001"},
                        }
                        for base in ("BTC", "ETH")
                    ],
                },
            },
        )

    transport = httpx.MockTransport(response)

    async def preflight(allowed: bool) -> dict[str, object]:
        return await ensure_catalogue(
            dsn,
            settings,
            scopes=[BYBIT, BYBIT],
            allow_network=allowed,
            start=BASE,
            end=BASE + 3 * DAY,
            transport=transport,
        )

    assert (await preflight(False))["counts"] == {"unresolved": 1}
    async with database_connection(dsn) as c:
        assert await (
            await c.execute("SELECT COUNT(*) FROM catalog_instrument_syncs")
        ).fetchone() == (0,)
    with pinned_registry(str(uuid4())), pytest.raises(DatabaseError):
        await preflight(True)
    assert not calls
    assert (await preflight(True))["counts"] == {"fetched": 1}
    assert (await preflight(True))["counts"] == {"reused": 1}
    for expected in [1, 0]:
        report = await ensure_metadata(
            dsn, settings, paths=paths, exchanges=["bybit"], markets=["linear"], transport=transport
        )
        assert report["cached"] == ["bybit.linear"]
        historical = obj(report["historical_metadata"])
        assert historical["catalogue_examined"] == 1
        assert historical["new_specifications"] == expected
        assert historical["normalization_readiness"] == {
            "registered_archives": 6,
            "eligible_archives": 6,
            "blocked_archives": 0,
        }
    assert calls == ["api.bybit.com"]
    subset = await enrich_registry(dsn, paths, archive_ids=(ids[0],))
    assert (
        subset["new_specifications"] == 0
        and subset["normalization_readiness"]["eligible_archives"] == 1
    )
    assert (await enrich_registry(dsn, paths, archive_ids=()))["catalogue_examined"] == 0
    async with database_connection(dsn) as c:
        first = await (
            await c.execute(
                "SELECT namespace,fingerprint,definition FROM historical_specification_evidence"
            )
        ).fetchall()
        assert len(first) == 1
        namespace, _, definition = first[0]
        assert namespace == NAMESPACE
        assert definition["historically_verified"] is False
        assert definition["assumed_applicable_from"] == BASE.isoformat()
        assert definition["assumed_applicable_to"] == (BASE + 3 * DAY).isoformat()
        await c.execute("UPDATE catalog_instrument_specs SET tick_size='0.25'")
        refreshed = await enrich(c, paths, scope=EnrichmentScope(archive_ids=tuple(ids)))
        assert refreshed["new_specifications"] == 1
        after = await (
            await c.execute(
                "SELECT namespace,fingerprint,definition FROM historical_specification_evidence ORDER BY id"
            )
        ).fetchall()
        assert len(after) == 2 and after[:1] == first
        assert after[-1][2]["tick_size"] == "0.25"
        await c.execute("DELETE FROM catalog_instrument_specs")
    assert (await preflight(True))["counts"] == {"reused": 1}
    assert calls == ["api.bybit.com"]


async def test_intersect_identifiers_markets_and_intervals(
    database: Connection, tmp_path: Path
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    other: Request = ("binance", "spot", "spot", "instrument", "BTCUSDT")
    missing: Request = ("bybit", "perpetual", "linear", "instrument", "OTHER")
    for day, request in enumerate((BYBIT, other, missing)):
        await instrument(database, request, None if request == missing else "0.001")
        await archive(database, paths, request, day=day)
    pairs = (("bybit", "linear"), ("binance", "spot"))
    narrow = EnrichmentScope(
        markets=pairs, symbols=("BTCUSDT",), start=BASE + DAY, end=BASE + 2 * DAY
    )
    raw = await archives(database, paths, narrow)
    assert [r["exchange"] for r in raw] == ["binance"]
    result = await enrich(database, paths, scope=EnrichmentScope(markets=pairs))
    assert result["status"] == "partial"
    assert result["concrete_instruments"]["unresolved"] == 1
    assert result["normalization_readiness"]["eligible_archives"] == 2
    data = await (
        await database.execute(
            "SELECT definition FROM historical_specification_evidence ORDER BY id"
        )
    ).fetchall()
    assert [d[0]["assumed_applicable_to"] for d in data] == [
        (BASE + DAY).isoformat(),
        (BASE + DAY * 2).isoformat(),
    ]
    for testing in (True, False):
        with database_environment(testing=testing):
            flag = "--testing" if testing else "--production"
            with pytest.raises(
                FinThesisError,
                match=f"ft init --exchange bybit --market linear --symbol OTHER --missing {flag}",
            ):
                await resolution.specification(
                    database,
                    "bybit/perpetual/linear/OTHER",
                    {"start_at": BASE, "end_at": BASE + DAY},
                )


async def test_explicit_evidence_priority_and_conflict(
    database: Connection, tmp_path: Path
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    await instrument(database, BYBIT)
    raw = await archive(database, paths, BYBIT)
    scope = EnrichmentScope(archive_ids=(raw,))
    for index, (kind, tick) in enumerate(
        [
            ("historical_declaration", "0.1"),
            ("historical_declaration", "0.7"),
            ("historically_verified", "0.5"),
        ]
    ):
        await database.execute(
            """INSERT INTO historical_specification_evidence(namespace,instrument_id,evidence_kind,fingerprint,definition)
            SELECT namespace,instrument_id,?,?,? FROM historical_instrument_authority WHERE identity_key='bybit/perpetual/linear/BTCUSDT'""",
            (
                kind,
                str(index) * 64,
                {
                    "quantity_type": "base",
                    "base_asset": "BTC",
                    "quote_asset": "USDT",
                    "tick_size": tick,
                    "valid_from": BASE.isoformat(),
                    "valid_to": (BASE + DAY).isoformat(),
                },
            ),
        )
        report = await enrich(database, paths, scope=scope)
        assert report["new_specifications"] == 0
        assert report["concrete_instruments"]["unresolved" if index == 1 else kind] == 1
        assert report["status"] == ("partial" if index == 1 else "complete")


async def test_family_discovery_archive_member_and_profile_reuse(
    database: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    profile_root = tmp_path / "pinned"
    binary = tmp_path / "normalizer"
    calls: list[str] = []
    digest = "a"
    profile_id = "okx.future.linear.trades"
    symbol = "BTC-USDT-260925"

    def profiles(paths: ProjectPaths, root: Path, executable: Path) -> dict[str, Any]:
        assert root == profile_root and executable == binary
        return {"profiles": [{"id": profile_id, "fingerprint": digest}]}

    def discover(*args: Any) -> dict[str, Any]:
        assert args[-2:] == (profile_root, binary)
        calls.append(digest)
        return {
            "symbols": [symbol],
            "members": [{"symbol": symbol, "archive_member": "September.csv"}],
        }

    async def fingerprint(*args: Any) -> dict[str, str]:
        return {profile_id: digest}

    monkeypatch.setattr(service, "validate_catalogue", profiles)
    monkeypatch.setattr(service, "discover", discover)
    monkeypatch.setattr(resolution, "profile_fingerprints", fingerprint)
    await instrument(database, ("okx", "future", "linear", "instrument", "BTC-USDT-261225"))
    await instrument(database, ("okx", "future", "linear", "instrument", "OTHER-261225"))
    raw = await archive(database, paths, ("okx", "future", "linear", "family", "BTC-USDT"))
    scope = EnrichmentScope(archive_ids=(raw,))
    for digest, decode in [("a", 1), ("b", 1), ("a", 0)]:
        report = await enrich(
            database, paths, scope=scope, profile_root=profile_root, executable=binary
        )
        assert report["archive_discovery"] == {"decoded": decode, "cache_reused": 1 - decode}
        assert report["concrete_instruments"]["reference_contract_inferred"] == 1
        assert report["catalogue_examined"] == 1
        assert report["instrument_families"]["members_resolved"] == 2
        row = (await archives(database, paths, scope))[0]
        instruments, evidence = await resolution.family(database, paths, row)
        assert [i["symbol"] for i in instruments] == [symbol]
        assert evidence["profile_fingerprint"] == digest
        assert evidence["specifications"][0]["kind"] == "reference_contract_inferred"
    assert calls == ["a", "b"]


async def test_scoped_lookup_ignores_large_unrelated_inventory(
    database: Connection, tmp_path: Path
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    await instrument(database, BYBIT)
    raw = await archive(database, paths, BYBIT)
    await database.execute("""WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM seq WHERE n<16139)
        INSERT INTO catalog_instruments(exchange_id,symbol,instrument_type,market_category,base_asset,quote_asset)
        SELECT (SELECT id FROM catalog_exchanges WHERE code='bybit'),'T'||n,'perpetual','linear','BTC','USDT' FROM seq""")
    await database.execute(
        """INSERT INTO historical_raw_objects(exchange_id,scope_key,scope_json,data_type,source_object_key,filename,start_at,end_at)
        SELECT exchange_id,symbol,json_object('instrument_type','perpetual','market_category','linear','scope_kind','instrument','scope_identifier',symbol),
        'trades',symbol,symbol,?,? FROM catalog_instruments WHERE symbol<>'BTCUSDT'""",
        (BASE, BASE + DAY),
    )
    await database.execute(
        """INSERT INTO historical_local_archives(remote_archive_id,storage_root_key,relative_path,status,bytes_written,sha256,downloaded_at)
        SELECT id,?,filename,'complete',1,repeat('b',64),utc_now() FROM historical_raw_objects WHERE scope_key<>'BTCUSDT'""",
        (root_key(paths.raw_dir),),
    )
    for scope in (
        EnrichmentScope(archive_ids=(raw,)),
        EnrichmentScope(markets=(("bybit", "linear"),), symbols=("BTCUSDT",)),
    ):
        result = await enrich(database, paths, scope=scope)
        assert result["catalogue_examined"] == 1
        assert result["normalization_readiness"]["registered_archives"] == 1
        assert result["status"] == "complete"


@pytest.mark.engine
async def test_real_engine_discovers_and_reuses_pinned_family(
    database: Connection, tmp_path: Path
) -> None:
    import os
    import zipfile

    from forge.historical.engine.managed import checksum

    if os.environ.get("FINTHESIS_FORGE_INTEGRATION") != "1":
        pytest.skip("explicit opt-in required")
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    binary = Path(
        os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", str(ROOT / ".bin/finthesis-normalize"))
    )
    profile_root = tmp_path / "pinned"
    profile = Path("profiles/trades/okx.future.linear.trades.toml")
    (profile_root / profile).parent.mkdir(parents=True)
    (profile_root / profile).write_bytes(
        (ROOT / "data/.config/engine/normalize" / profile).read_bytes()
    )
    runtime = paths.runtime_config("normalize")
    runtime.parent.mkdir(parents=True)
    runtime.write_bytes(
        (ROOT / "engine/src/shared/historical/config/fixtures/runtime.toml").read_bytes()
    )
    await instrument(database, ("okx", "future", "linear", "instrument", "BTC-USD_UM-261225"))
    await database.execute("UPDATE catalog_instruments SET quote_asset='USD'")
    await database.execute(
        "UPDATE catalog_instrument_specs SET quantity_type='contracts',contract_value='0.01',contract_value_asset='BTC'"
    )
    local = await archive(database, paths, ("okx", "future", "linear", "family", "BTC-USD_UM"))
    paths.raw_dir.mkdir(parents=True)
    source = paths.raw_dir / "BTC-USD_UM-futureschain-trades-2026-10-27.zip"
    with zipfile.ZipFile(source, "w") as archive_file:
        archive_file.writestr(
            "trades.csv",
            "instrument_name,trade_id,side,price,size,created_time,source\nBTC-USD_UM-261030,1,buy,100,1,100,0\nBTC-USD_UM-261225,2,buy,100,1,101,0\n",
        )
    await database.execute(
        "UPDATE historical_local_archives SET bytes_written=?,sha256=?,relative_path=? WHERE id=?",
        (source.stat().st_size, checksum(source), source.name, local),
    )
    scope = EnrichmentScope(archive_ids=(local,))
    original = source.read_bytes()
    # Change the ZIP local timestamp without changing size or member payload.
    changed = bytearray(original)
    changed[10] ^= 1
    source.write_bytes(changed)
    blocked = await enrich(
        database, paths, scope=scope, profile_root=profile_root, executable=binary
    )
    assert "SHA-256 fingerprints differ from registry pins" in blocked["blockers"][0]["reason"]
    assert blocked["archive_discovery"]["decoded"] == 0
    source.write_bytes(original)
    for expected in [1, 0]:
        report = await enrich(
            database, paths, scope=scope, profile_root=profile_root, executable=binary
        )
        assert report["status"] == "complete", report["blockers"]
        assert report["archive_discovery"] == {"decoded": expected, "cache_reused": 1 - expected}
        row = (await archives(database, paths, scope))[0]
        members, evidence = await resolution.family(
            database, paths, row, profile_root=profile_root, executable=binary
        )
        assert [m["symbol"] for m in members] == ["BTC-USD_UM-261030", "BTC-USD_UM-261225"]
        assert evidence["discovery"]["normalization_executed"] is False


async def test_mixed_scope_preflight_isolates_provider_failures() -> None:
    calls: list[str] = []

    def response(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.host == "api.bybit.com":
            assert req.url.params["category"] == "linear"
            return httpx.Response(200, json={"retCode": 1})
        assert req.url.host == "api.binance.com"
        return httpx.Response(
            200,
            json={
                "symbols": [
                    {
                        "symbol": "BTCUSDT",
                        "baseAsset": "BTC",
                        "quoteAsset": "USDT",
                        "status": "TRADING",
                        "filters": [
                            {"filterType": "LOT_SIZE", "stepSize": "0.01"},
                            {"filterType": "PRICE_FILTER", "tickSize": "0.1"},
                        ],
                    }
                ]
            },
        )

    scopes: list[Request] = [
        BYBIT,
        ("binance", "spot", "spot", "instrument", "BTCUSDT"),
        ("fixture", "spot", "spot", "instrument", "BTCUSDT"),
    ]
    result = await ensure_catalogue(
        database_dsn(),
        HttpSettings(),
        scopes=scopes,
        allow_network=True,
        transport=httpx.MockTransport(response),
    )
    assert result["status"] == "partial"
    assert result["counts"] == {"failed": 1, "fetched": 1, "skipped": 1}
    assert sorted(calls) == ["/api/v3/exchangeInfo", "/v5/market/instruments-info"]
