"""Studio HTTP routes for canonical schemas and custom publications."""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest

from forge.canonical import service
from forge.shared.database.connection import database_connection, database_dsn, selected_registry_id
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs/content/examples/canonical-schemas"


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Path:
    candidate = Path(
        os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", str(ROOT / ".bin/finthesis-normalize"))
    )
    if not candidate.is_file():
        pytest.skip("set FINTHESIS_TEST_NORMALIZE_BINARY to the freshly built normalizer")
    monkeypatch.setenv("FINTHESIS_ENGINE_BINARY", str(candidate))
    return candidate


@pytest.mark.asyncio
async def test_schema_routes_validate_list_and_register(
    tmp_path: Path, engine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from forge.studio import canonical_routes

    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").write_text('[project]\nname = "finthesis"\n', encoding="utf-8")
    context = build_context(project_root=root, testing=True)
    async with database_connection(database_dsn(root)) as connection:
        async with connection.transaction():
            cursor = await connection.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'")
            exchange = await cursor.fetchone()
            assert exchange is not None
            cursor = await connection.execute(
                """INSERT INTO catalog_instruments
                   (exchange_id,symbol,instrument_type,market_category)
                   VALUES (?,?,?,?) RETURNING id""",
                (int(exchange[0]), "BTCUSDT", "perpetual", "linear"),
            )
            inserted = await cursor.fetchone()
            assert inserted is not None
            instrument_id = int(inserted[0])
    app = FastAPI()
    app.include_router(canonical_routes.router(context))
    text = (EXAMPLES / "funding_rate.toml").read_text(encoding="utf-8")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        inventory = (await client.get("/schemas")).raise_for_status().json()
        assert [item["id"] for item in inventory["builtin"]] == ["trade", "l2_level_update"]
        assert all(item["editable"] is False for item in inventory["builtin"])
        assert inventory["custom"] == []

        builtin = (await client.get("/schemas/trade")).raise_for_status().json()
        assert builtin["read_only"] is True
        assert (await client.get("/schemas/unknown_schema")).status_code == 404

        validation = (
            (await client.post("/schemas/validate", json={"text": text})).raise_for_status().json()
        )
        assert validation["valid"] is True
        assert validation["schema"]["id"] == "funding_rate"
        invalid = (
            (await client.post("/schemas/validate", json={"text": "schema_version = 1\n"}))
            .raise_for_status()
            .json()
        )
        assert invalid["valid"] is False
        assert invalid["issues"][0]["code"] == "malformed_document"

        registry = await selected_registry_id(context.paths.root)
        registered = (
            (await client.post("/schemas/register", json={"registry": registry, "text": text}))
            .raise_for_status()
            .json()
        )
        assert registered["reference"] == "funding_rate@1"
        mismatch = await client.post("/schemas/register", json={"registry": "0" * 36, "text": text})
        assert mismatch.status_code == 409

        inventory = (await client.get("/schemas")).raise_for_status().json()
        assert [item["reference"] for item in inventory["custom"]] == ["funding_rate@1"]
        shown = (await client.get("/schemas/funding_rate")).raise_for_status().json()
        assert shown["read_only"] is False
        assert shown["schema"]["definition"] == text
        assert shown["schema"]["fingerprint"] == registered["fingerprint"]

        profile_text = (EXAMPLES / "bybit.perpetual.linear.funding_rate.toml").read_text(
            encoding="utf-8"
        )
        profile = (
            (await client.post("/canonical/profiles/validate", json={"text": profile_text}))
            .raise_for_status()
            .json()
        )
        assert len(profile["fingerprint"]) == 64
        installed = (
            (await client.post("/canonical/profiles/register", json={"text": profile_text}))
            .raise_for_status()
            .json()
        )
        assert installed["id"] == "bybit.perpetual.linear.funding_rate"
        assert (await client.get("/canonical/profiles")).raise_for_status().json()["profiles"][0][
            "id"
        ] == "bybit.perpetual.linear.funding_rate"
        assert (await client.get("/canonical/recordings")).raise_for_status().json() == {
            "recordings": []
        }
        assert (await client.get("/canonical/datasets")).raise_for_status().json() == {
            "publications": []
        }

        # Recording inspection returns Engine evidence without registering.
        raw = root / "data/raw/recordings"
        raw.mkdir(parents=True)
        recording_path = raw / "funding.csv"
        recording_path.write_text(
            "fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime\n"
            "1700000000000,0.0001,65000.5,64990.25,1700028800000\n",
            encoding="utf-8",
        )
        evidence = (
            (
                await client.post(
                    "/canonical/recordings/inspect",
                    json={"path": str(recording_path), "format": "csv", "header": True},
                )
            )
            .raise_for_status()
            .json()
        )
        assert evidence["columns"] == [
            "fundingTime",
            "fundingRate",
            "markPrice",
            "indexPrice",
            "nextFundingTime",
        ]
        assert (await client.get("/canonical/recordings")).raise_for_status().json() == {
            "recordings": []
        }
        registered = (
            (
                await client.post(
                    "/canonical/recordings",
                    json={
                        "path": str(recording_path),
                        "instrument_id": instrument_id,
                        "format": "csv",
                        "header": True,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        recording_id = registered["recording"]["id"]

        # Prepare only compiles the pinned job; execute publishes and registers.
        prepared = (
            (
                await client.post(
                    "/canonical/normalize",
                    json={
                        "registry": registry,
                        "profile_id": "bybit.perpetual.linear.funding_rate",
                        "recording_id": recording_id,
                        "execute": False,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        assert "receipt" not in prepared
        assert prepared["prepared"]["dataset_id"] > 0
        executed = (
            (
                await client.post(
                    "/canonical/normalize",
                    json={
                        "registry": registry,
                        "profile_id": "bybit.perpetual.linear.funding_rate",
                        "recording_id": recording_id,
                        "dataset_name": "studio-funding",
                        "execute": True,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        receipt = executed["receipt"]
        assert receipt["events_written"] == 1
        assert receipt["integrity_status"] == "ok"
        dataset_id = receipt["registration"]["dataset_id"]
        listing = (await client.get("/canonical/datasets")).raise_for_status().json()
        assert [item["dataset_id"] for item in listing["publications"]] == [dataset_id]
        detail = (await client.get(f"/canonical/datasets/{dataset_id}")).raise_for_status().json()
        assert detail["integrity"]["integrity_status"] == "ok"
        assert detail["lineage"]["recordings"][0]["recording_id"] == recording_id
        assert (await client.get("/canonical/datasets/9999")).status_code == 404
        # Merge requires at least two inputs.
        assert (
            await client.post(
                "/canonical/merge",
                json={"registry": registry, "dataset_ids": [dataset_id], "execute": False},
            )
        ).status_code == 422
    # The registry can only use canonical schema rows created by Forge services.
    async with database_connection(database_dsn(context.paths.root)) as connection:
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_schemas")
        assert (await cursor.fetchone()) == (1,)
    assert service.catalogue(ProjectPaths.resolve(root=root)).is_dir()


@pytest.mark.asyncio
async def test_custom_execution_uses_shared_studio_operation_management(
    tmp_path: Path, engine: Path
) -> None:
    import asyncio

    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from forge.application.controller import Controller
    from forge.studio import canonical_routes, operations

    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").write_text('[project]\nname = "finthesis"\n', encoding="utf-8")
    context = build_context(project_root=root, testing=True)
    async with database_connection(database_dsn(root)) as connection:
        async with connection.transaction():
            cursor = await connection.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'")
            exchange = await cursor.fetchone()
            assert exchange is not None
            cursor = await connection.execute(
                """INSERT INTO catalog_instruments
                   (exchange_id,symbol,instrument_type,market_category)
                   VALUES (?,?,?,?) RETURNING id""",
                (int(exchange[0]), "BTCUSDT", "perpetual", "linear"),
            )
            inserted = await cursor.fetchone()
            assert inserted is not None
            instrument_id = int(inserted[0])
    controller = Controller(context)
    app = FastAPI()
    app.include_router(operations.router(context, controller))
    app.include_router(canonical_routes.router(context, controller))
    schema_text = (EXAMPLES / "funding_rate.toml").read_text(encoding="utf-8")
    profile_text = (EXAMPLES / "bybit.perpetual.linear.funding_rate.toml").read_text(
        encoding="utf-8"
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        registry = await selected_registry_id(context.paths.root)
        (
            await client.post("/schemas/register", json={"registry": registry, "text": schema_text})
        ).raise_for_status()
        (
            await client.post("/canonical/profiles/register", json={"text": profile_text})
        ).raise_for_status()
        raw = root / "data/raw/recordings"
        raw.mkdir(parents=True)
        recording_path = raw / "funding.csv"
        recording_path.write_text(
            "fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime\n"
            "1700000000000,0.0001,65000.5,64990.25,1700028800000\n",
            encoding="utf-8",
        )
        registered = (
            (
                await client.post(
                    "/canonical/recordings",
                    json={
                        "path": str(recording_path),
                        "instrument_id": instrument_id,
                        "format": "csv",
                        "header": True,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        response = (
            (
                await client.post(
                    "/canonical/normalize",
                    json={
                        "registry": registry,
                        "profile_id": "bybit.perpetual.linear.funding_rate",
                        "recording_id": registered["recording"]["id"],
                        "dataset_name": "background-funding",
                        "execute": True,
                        "background": True,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        operation = response["operation"]
        assert "receipt" not in response
        observed: dict[str, object] = {}
        for _ in range(100):
            observed = (
                (await client.get(f"/canonical/operations/{operation['id']}"))
                .raise_for_status()
                .json()
            )
            if observed["state"] not in ("running", "interrupting"):
                break
            await asyncio.sleep(0.05)
        assert observed["state"] == "completed", observed
        result = observed["result"]
        assert isinstance(result, dict)
        assert result["receipt"]["events_written"] == 1
        listing = (await client.get("/operations")).raise_for_status().json()["operations"]
        assert any(item["id"] == operation["id"] for item in listing)
        publications = (
            (await client.get("/canonical/datasets")).raise_for_status().json()["publications"]
        )
        assert [item["dataset_id"] for item in publications] == [
            result["receipt"]["registration"]["dataset_id"]
        ]
