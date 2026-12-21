"""Integrity checks and guarded registration metadata writes through Studio."""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.datasets import migration
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.sqlite import json_text
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context
from forge.studio.datasets import router
from forge.tests.registration_oracle import registration_fixture

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.fixture
def client(workspace: Path) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(router(build_context(project_root=workspace, testing=True)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
@pytest.mark.usefixtures("engine_fingerprints")
async def test_verify_and_refresh(workspace: Path, client: httpx.AsyncClient) -> None:
    async with client:
        from forge.tests.integration.inspection_fixture import starter

        await starter(ProjectPaths.resolve(root=workspace))
        row = (await client.get("/datasets")).raise_for_status().json()["rows"][0]
        files = (await client.get(f"/datasets/{row['key']}/files")).raise_for_status().json()
        assert files["files"] == ["1"]
        target = {"key": row["key"], "file": "1"}
        prefix = "/datasets/checks/"
        assert (
            await client.post(prefix + "verify", json=target | {"file": "99"})
        ).status_code == 409
        verified = (await client.post(prefix + "verify", json=target)).raise_for_status().json()
        assert verified["status"] == "verified" and len(verified["checksum"]) == 64
        preview = (
            (await client.post(prefix + "summary/review", json=target)).raise_for_status().json()
        )
        assert preview["memberships"] == "2"
        async with database_connection(database_dsn(workspace)) as connection:
            await connection.execute(
                """UPDATE historical_datasets SET operation_details=json_set(operation_details,'$.summary_version',0) WHERE id=1"""
            )
        assert (
            await client.post(
                prefix + "summary/confirm", json=target | {"digest": preview["digest"]}
            )
        ).status_code == 409
        fresh = (
            (await client.post(prefix + "summary/review", json=target)).raise_for_status().json()
        )
        applied = (
            (
                await client.post(
                    prefix + "summary/confirm", json=target | {"digest": fresh["digest"]}
                )
            )
            .raise_for_status()
            .json()
        )
        assert applied["status"] == "refreshed"
        async with database_connection(database_dsn(workspace)) as connection:
            summary = await (
                await connection.execute(
                    "SELECT operation_details FROM historical_datasets WHERE id=1"
                )
            ).fetchone()
            assert summary and summary[0]["summary_version"] == 1
        (manifest,) = await asyncio.to_thread(
            lambda: list(workspace.glob("data/synthetic/*/datasets/merged/501/manifest.json"))
        )
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        assert (await client.post(prefix + "verify", json=target)).status_code == 409


@pytest.mark.asyncio
async def test_legacy_registration(
    workspace: Path, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only the historical Rust verifier is substituted. Registration and conflicts use SQLite.
    metadata: dict[str, Any] = dict(
        manifest_sha256="a" * 64,
        processing_job_sha256="b" * 64,
        processing_runtime_sha256="c" * 64,
        engine_dataset_id="900",
        instrument_namespace="studio",
        inventory_sha256={"part.parquet": "d" * 64},
    )

    def verified(paths: ProjectPaths, source: Path) -> dict[str, Any]:
        assert paths.root == workspace and source == workspace / "legacy"
        return registration_fixture(
            dict(
                **metadata,
                operation="normalize",
                content_type="trades",
                path=str(source),
                manifest_path=str(source / "manifest.json"),
                resolved_job={},
                manifest={
                    "files": [
                        {
                            "path": "part.parquet",
                            "rows": 1,
                            "size_bytes": 10,
                            "start_timestamp_ns": 1,
                            "end_timestamp_ns": 1,
                        }
                    ]
                },
            )
        )

    monkeypatch.setattr(migration, "verify", verified)
    async with database_connection(database_dsn(workspace)) as connection:
        for operation, details in [("normalize", metadata), ("merge", {})]:
            await connection.execute(
                """INSERT INTO historical_datasets(data_type,start_timestamp_ns,end_timestamp_ns,storage_format,
                storage_path,status,completed_at,operation,storage_root_key,operation_details)
                VALUES('trade',1,1,'parquet',?,'complete',utc_now(),?,?,?)""",
                (str(workspace / "legacy"), operation, str(workspace), json_text(details)),
            )
    async with client:
        prefix = "/datasets/checks/migration/"
        preview = (await client.post(prefix + "review")).raise_for_status().json()
        assert preview["conflicts"] == "1"
        assert [x["status"] for x in preview["items"]] == ["eligible", "conflict"]
        assert str(workspace) not in str(preview)
        assert (await client.post(prefix + "confirm", json={"digest": "0" * 64})).status_code == 409
        # A late candidate without an approval cannot be registered, even if it verifies.
        guarded = await migration.migrate(
            ProjectPaths.resolve(root=workspace), dry_run=False, reviewed={}
        )
        assert guarded["conflict_count"] == 2
        result = (
            (await client.post(prefix + "confirm", json={"digest": preview["digest"]}))
            .raise_for_status()
            .json()
        )
        assert result["applied"] and result["items"][0]["publication"] == "1"
        assert result["items"][1]["status"] == "conflict"
        assert (
            await client.post(prefix + "confirm", json={"digest": preview["digest"]})
        ).status_code == 409
        row = (await client.get("/datasets?stage=Normalized")).raise_for_status().json()["rows"][0]
        files = (await client.get(f"/datasets/{row['key']}/files")).raise_for_status().json()
        assert files == {"files": ["3"], "more": False}
