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
    # The registry can only use canonical schema rows created by Forge services.
    async with database_connection(database_dsn(context.paths.root)) as connection:
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_schemas")
        assert (await cursor.fetchone()) == (1,)
    assert service.catalogue(ProjectPaths.resolve(root=root)).is_dir()
