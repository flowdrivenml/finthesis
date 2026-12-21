"""Public inspection must preserve registry state and authority boundaries."""

import json
from pathlib import Path
from uuid import uuid4

import pytest

from forge.orchestration import registry
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.identity import RunOperation
from forge.shared.paths import ProjectPaths
from forge.workflows import WorkflowError, Workflows

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


async def test_invalid_timeline_cannot_refresh_file_metadata(workspace: Path) -> None:
    from forge.tests.integration.inspection_fixture import starter

    paths = ProjectPaths.resolve(root=workspace)
    publication = await starter(paths)
    ft = Workflows.open(project_root=workspace, testing=True)
    async with database_connection(database_dsn(workspace)) as connection:
        await connection.execute(
            "UPDATE historical_datasets SET operation_details=? WHERE id=1", ('{"sentinel":true}',)
        )

        async def detail() -> object:
            row = await (
                await connection.execute(
                    "SELECT operation_details FROM historical_datasets WHERE id=1"
                )
            ).fetchone()
            assert row is not None
            return row[0]

        before = await detail()
        with pytest.raises(WorkflowError, match="timeline reference"):
            await ft.datasets.inspect("timeline", file_id=1)
        with pytest.raises(WorkflowError, match="exactly one"):
            await ft.datasets.inspect("timeline", timeline_reference="bogus", file_id=1)
        with pytest.raises(WorkflowError, match="exactly one"):
            await ft.datasets.inspect("show", file_id=1, publication_id=publication)
        with pytest.raises(WorkflowError, match="timeline reference"):
            await ft.datasets.inspect("show", timeline_reference="invalid")
        with pytest.raises(WorkflowError, match="file part"):
            await ft.datasets.inspect("head", output_ref="a" * 64)
        with pytest.raises(WorkflowError, match="64-digit"):
            await ft.datasets.inspect("show", output_ref="")
        assert before == await detail()


async def test_timeline_reference_roundtrip(workspace: Path) -> None:
    from forge.tests.integration.inspection_fixture import starter

    await starter(ProjectPaths.resolve(root=workspace))
    ft = Workflows.open(project_root=workspace, testing=True)
    rows = await ft.datasets.timelines(operation="merge")
    row = rows["timelines"][0]
    detail = await ft.datasets.inspect("timeline", timeline_reference=row["timeline_reference"])
    assert detail["timeline"] == row
    assert (await ft.datasets.find(operation="merge"))["publications"][0]["publication_id"] == 1


async def test_retained_run_requires_exact_registry_and_environment(workspace: Path) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    identity = await ft.registry_id()
    name = str(uuid4())
    folder = ProjectPaths.resolve(root=workspace).runs_dir / name
    folder.mkdir(parents=True)
    report = folder / "report.json"
    logs = folder / "events.jsonl"
    logs.write_text('{"event":"retained"}\n')
    valid = {"run_id": name, "registry_id": identity, "environment": "testing", "state": "complete"}
    for change in (
        {"registry_id": str(uuid4())},
        {"environment": "production"},
        {"run_id": str(uuid4())},
        {"registry_id": None},
    ):
        report.write_text(json.dumps({**valid, **change}))
        for inspect in (ft.runs.report, ft.runs.logs, ft.runs.show):
            with pytest.raises(WorkflowError, match="verified"):
                await inspect(name)
    report.write_text(json.dumps(valid))
    assert await ft.runs.report(name) == valid
    assert (await ft.runs.logs(name))["events"] == [{"event": "retained"}]
    assert await ft.runs.show(name) == valid


async def test_indexed_status_and_logs(workspace: Path) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    ft = Workflows.open(project_root=workspace, testing=True)
    job = await registry.begin(paths, RunOperation.NORMALIZE, "run", recipe="fixture")
    (job.root / "events.jsonl").write_text('{"event":"started"}\n{"event":"failed"}\n')
    await job.finish({"status": "failed"})
    assert (await ft.runs.show(job.id))["status"] == "failed"
    assert (await ft.runs.report(job.id))["run_id"] == job.id
    assert (await ft.runs.logs(job.id, limit=1))["events"] == [{"event": "started"}]
