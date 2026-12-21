"""Guarded Studio actions on disposable SQLite registries and fixture evidence."""

import hashlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.application.controller import Controller
from forge.datasets import explicit_delete
from forge.historical.engine.managed import checksum
from forge.orchestration import registry
from forge.shared.database import connection
from forge.shared.database.migrations import migrate_database
from forge.shared.database.sqlite import json_text
from forge.shared.identity import RunOperation
from forge.startup.context import ApplicationContext, build_context
from forge.studio import administration, system
from tests.integration.storage.test_browsing import RegistryFixture

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


@pytest.fixture
def context(workspace: Path) -> ApplicationContext:
    current = build_context(project_root=workspace, testing=True)
    current.paths.ensure_application_directories()
    return current


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(system.router(context))
    app.include_router(administration.router(context, Controller(context)))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        yield session


async def review(client: httpx.AsyncClient, route: str, **body: object) -> dict[str, Any]:
    return dict((await client.post(f"/admin/{route}/preview", json=body)).raise_for_status().json())


async def confirm(
    client: httpx.AsyncClient, plan: dict[str, Any], code: int = 200
) -> dict[str, Any]:
    result = await client.post("/admin/confirm", json={"id": plan["id"], "target": plan["target"]})
    assert result.status_code == code, result.text
    return dict(result.json())


async def test_multiple_settings(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    current = (await client.get("/configuration")).raise_for_status().json()
    body = {
        "section": "application",
        "version": current[0]["version"],
        "field": "http.max_concurrent",
        "value": "5",
    }
    for field in ("http.max_concurrent", "presentation.editor"):
        bad = {**body, "additional": [{"field": field, "value": "7"}]}
        assert (await client.post("/configuration/preview", json=bad)).status_code in {422, 403}
    valid = {**body, "additional": [{"field": "http.max_attempts", "value": "7"}]}
    proposal = (await client.post("/configuration/preview", json=valid)).raise_for_status().json()
    assert [row["after"] for row in proposal["updates"]] == ["5", "7"]
    (await client.post("/configuration/confirm", json={"id": proposal["id"]})).raise_for_status()
    saved = context.paths.settings_file.read_text()
    assert "max_concurrent" in saved and "max_attempts" in saved


async def test_restore_separate(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    root = context.paths.root
    identity = await connection.selected_registry_id(root)
    body = {"action": "backup", "registry": identity}
    plan = (await client.post("/storage/preview", json=body)).raise_for_status().json()
    (await client.post("/storage/confirm", json={"id": plan["id"]})).raise_for_status()
    assert (
        await client.post("/admin/restore/preview", json={"backup_id": "../../etc"})
    ).status_code == 422
    approved = await review(client, "restore", backup_id=plan["id"])
    await confirm(client, approved)
    assert Path(connection.database_dsn(root)).with_name(approved["target"] + ".sqlite3").is_file()
    assert await connection.selected_registry_id(root) == identity
    await confirm(client, approved, 409)


async def test_initial_migration(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    def isolated(root: Path | None) -> Path:
        return context.paths.root / "new"

    monkeypatch.setattr(connection, "registry_directory", isolated)
    app = FastAPI()
    app.include_router(administration.router(context, Controller(context)))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        plan = await review(session, "migrate")
        assert plan["rows"]
        approval = {"id": plan["id"], "target": plan["target"]}
        (await session.post("/admin/migrate/confirm", json=approval)).raise_for_status()
        assert await connection.selected_registry_id(context.paths.root)
        assert (await session.get("/admin/database")).status_code == 409


async def test_archive_review_and_reopen(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    paths = context.paths
    async with connection.database_connection(connection.database_dsn(paths.root)) as db:
        fixture = RegistryFixture(db, paths.raw_dir, "test")
        ids = [str(await fixture.external(source_key=name, symbol=name)) for name in ("AAA", "BBB")]
    archive = paths.raw_dir / "test/1.bin"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"fixture")
    before = await review(client, "bulk", action="verify", ids=ids)
    assert len(before["rows"]) == 2
    assert (await confirm(client, before))["rows"][0]["Outcome"] == "corrupt"
    page = (
        (await client.post("/storage/search", json={"origin": "external"}))
        .raise_for_status()
        .json()
    )
    assert page["total"] == "2"
    filters = {"origin": "external", "instrument": "AAA"}
    first = await review(client, "cleanup", action="delete", filters=filters)
    assert len(first["rows"]) == 1
    saved = await review(client, "cleanup", action="delete", plan=first["plan"])
    assert saved["rows"] == first["rows"]
    await confirm(client, {**first, "target": "wrong"}, 409)
    await confirm(client, first, 409)
    assert "Cleanup" in (await confirm(client, saved))["message"]
    assert not archive.exists()


async def test_retained_run(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    paths = context.paths
    identity = await connection.selected_registry_id(paths.root)
    name = str(uuid4())
    path = paths.runs_dir / name / "report.json"
    path.parent.mkdir(parents=True)
    pinned = path.parent / "historical/normalize.toml"
    pinned.parent.mkdir()
    pinned.write_text("workers = 2")
    details = {
        "kind": "historical_pipeline",
        "run_id": name,
        "environment": "testing",
        "registry_id": identity,
        "state": "complete",
        "started_at": "2026-11-20T00:00:00Z",
        "finished_at": "2026-11-20T00:00:04Z",
        "settings_files": {str(pinned): hashlib.sha256(pinned.read_bytes()).hexdigest()},
    }
    path.write_text(json.dumps(details))
    assert (await client.get("/admin/retained", params={"run": name})).is_success
    assert (
        "workers"
        in (await client.get("/admin/retained", params={"run": name, "view": "settings"}))
        .raise_for_status()
        .text
    )
    plan = await review(client, "repair", action="index")
    assert plan["rows"][0]["Status"] == "eligible"
    path.write_text(json.dumps({**details, "registry_id": str(uuid4())}))
    assert (await client.get("/admin/retained", params={"run": name})).status_code == 404
    await confirm(client, plan, 409)
    path.write_text(json.dumps(details))
    await confirm(client, await review(client, "repair", action="index"))
    assert await registry.show_index(paths, name)


@pytest.mark.parametrize("preserve", [True, False])
async def test_run_retirement(
    client: httpx.AsyncClient, context: ApplicationContext, preserve: bool
) -> None:
    execution = await registry.begin(
        context.paths, RunOperation.NORMALIZE, "run", recipe=uuid4().hex
    )
    await execution.finish({"status": "failed"})
    first = await review(client, "retire", runs=[execution.id], history_only=preserve)
    assert first["rows"][0]["Run"] == execution.id
    saved = await review(client, "retire", plan=first["plan"])
    assert saved["target"]
    assert "completed" in (await confirm(client, saved))["message"]
    assert execution.outcome.is_file() == preserve


@pytest.mark.usefixtures("engine_fingerprints")
async def test_conversion_deletion(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    paths = context.paths
    migrate_database(testing=False, project_root=paths.root)
    key = "e" * 64
    root = paths.datasets_dir / "converted" / "307"
    root.mkdir(parents=True)
    manifest = {
        "job_id": 307,
        "conversion": {"target_quote": "USDT"},
        "integrity": {"status": "pass"},
        "output": {
            "content_type": "trades",
            "files_written": 1,
            "first_timestamp_ns": 10,
            "last_timestamp_ns": 11,
            "files": [{"path": "part.parquet"}],
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest))
    (root / "execution.json").write_text("{}")
    (root / "conversion-runtime.json").write_text("{}")
    (root / "part.parquet").write_bytes(b"fixture")
    hashes = {item.name: checksum(item) for item in root.iterdir()}
    identity = await connection.selected_registry_id(paths.root)
    result = {
        "registry_id": identity,
        "work_key": key,
        "status": "complete",
        "input": {},
        "publication": {"manifest": str(root / "manifest.json"), "fingerprints": hashes},
    }
    async with connection.database_connection(connection.database_dsn(paths.root)) as db:
        await db.execute(
            """INSERT INTO historical_resolved_work(registry_id,operation,work_key,owner,evidence,result)
        VALUES (?,'convert',?,'convert-fixture',?,?)""",
            (identity, key, json_text({"path": str(root)}), json_text(result)),
        )
    plan = await review(client, "publications", ids=[], outputs=[key])
    assert plan["rows"][0]["Reference"] == key
    assert "complete" in (await confirm(client, plan))["message"]
    assert not root.exists()
    assert (await explicit_delete.inspect_conversion(paths, key))["state"] == "removed"


async def test_precise_inspection(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    from forge.tests.integration.inspection_fixture import starter

    publication = await starter(context.paths)

    async def inspect(view: str, **filters: object) -> list[dict[str, str]]:
        body = {"scope": "publication", "reference": str(publication), "view": view, **filters}
        result = (await client.post("/admin/physical", json=body)).raise_for_status()
        assert str(context.paths.root) not in result.text
        return list(result.json()["rows"])

    parts = await inspect("partitions")
    partition = parts[0]["reference"]
    groups = await inspect("row_groups", partition=partition)
    assert groups[0]["file"] == "1"
    rows = await inspect(
        "head", partition=partition, row_group=0, columns="event_timestamp_ns", limit=1
    )
    assert len(rows[0]["event_timestamp_ns"]) == 19
    assert await inspect("schema")
    assert await inspect("streams")
    assert await inspect("lineage", scope="file", reference="1", publication=True, checksums=True)
    assert (
        await client.post(
            "/admin/physical", json={"scope": "file", "view": "head", "reference": "../tmp"}
        )
    ).status_code == 422


async def test_data_root_uses_server_authorization(
    client: httpx.AsyncClient, context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = context.paths.root / "archive-volume"
    path.mkdir()
    link = context.paths.root / "linked"
    link.symlink_to(path)
    monkeypatch.setenv("FINTHESIS_DATA_ROOTS", f"{path}:{link}:/")
    response = (await client.get("/configuration")).raise_for_status()
    assert str(path) not in response.text
    setting = next(row for row in response.json() if row["field"] == "storage.data_root")
    assert len(setting["choices"]) == 1 and setting["editable"]
    body = {
        "section": "application",
        "version": setting["version"],
        "field": "storage.data_root",
        "value": setting["choices"][0],
    }
    assert (
        await client.post("/configuration/preview", json={**body, "value": "/tmp"})
    ).status_code == 403
    plan = (await client.post("/configuration/preview", json=body)).raise_for_status().json()
    assert plan["after"] == body["value"]
    path.rename(path.with_name("moved"))
    path.mkdir()
    assert (await client.post("/configuration/confirm", json={"id": plan["id"]})).status_code == 409
    updated = (await client.get("/configuration")).raise_for_status().json()
    setting = next(row for row in updated if row["field"] == "storage.data_root")
    plan = (
        (await client.post("/configuration/preview", json={**body, "value": setting["choices"][0]}))
        .raise_for_status()
        .json()
    )
    (await client.post("/configuration/confirm", json={"id": plan["id"]})).raise_for_status()
    assert str(path) in context.paths.settings_file.read_text()
    assert context.paths.data_root != path


async def test_production_cannot_request_testing_writes(workspace: Path) -> None:
    context = build_context(project_root=workspace, testing=False)
    migrate_database(project_root=workspace, testing=False)
    app = FastAPI()
    app.include_router(administration.router(context, Controller(context)))
    with connection.database_environment(testing=False):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as session:
            for route, body in (
                ("migrate", {}),
                ("restore", {"backup_id": "0" * 32}),
                ("retire", {"runs": [str(uuid4())]}),
                ("publications", {"ids": ["1"], "outputs": []}),
            ):
                assert (await session.post(f"/admin/{route}/preview", json=body)).status_code == 403
            assert not (await review(session, "repair", action="index"))["target"]
            assert not (await review(session, "duplicates", operation="all"))["target"]


async def test_unproven_duplicates_are_retained(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    from tests.integration.historical.test_publication_cleanup import seed

    paths = context.paths
    migrate_database(testing=False, project_root=paths.root)
    for name in ("101", "102"):
        await seed(paths, name, b"same")
    plan = await review(client, "duplicates", operation="normalize")
    assert len(plan["rows"]) == 2 and all(row["Removal"] == "Retain" for row in plan["rows"])
    result = await confirm(client, plan)
    assert "0 physical files" in result["message"]
    for name in ("101", "102"):
        assert (paths.datasets_dir / "normalized" / name / "part.parquet").read_bytes() == b"same"


async def test_build_rejects_unmanaged_commands(client: httpx.AsyncClient) -> None:
    for body in (
        {"target": "shell"},
        {"target": "convert", "command": "unexpected"},
        {"target": "merge", "jobs": 0},
    ):
        assert (await client.post("/admin/build/preview", json=body)).status_code == 422


async def test_canonical_unindexed_report_is_inspect_only(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    from forge.shared.identity import new_run_id

    name = str(new_run_id(RunOperation.PIPELINE))
    paths = context.paths
    report = paths.runs_dir / name / "report.json"
    report.parent.mkdir(parents=True)
    identity = await connection.selected_registry_id(paths.root)
    report.write_text(
        json.dumps(
            {
                "kind": "historical_pipeline",
                "run_id": name,
                "environment": "testing",
                "registry_id": identity,
                "state": "complete",
            }
        )
    )
    result = await review(client, "repair", action="index")
    assert result["rows"][0]["Run"] == name and result["target"] == ""
    assert (await client.get("/admin/retained", params={"run": name})).is_success
    assert await registry.show_index(paths, name) is None
