"""Research history never resumes studies, registers snapshots or blends projects."""

from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.lab import Research, StreamRequest, projects
from forge.lab.optimization import Input, Objective, Partition, StudyDefinition
from forge.lab.tracking import Metric, prepare, publish
from forge.shared.database.connection import database_connection, database_dsn
from forge.startup.context import build_context
from forge.studio import history
from forge.tests.old_results import register

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


@pytest.fixture
def project(workspace: Path) -> Research:
    paths = build_context(project_root=workspace, testing=True).paths
    return Research.open(projects.initialize(paths, "volume").id, root=workspace)


@pytest_asyncio.fixture
async def client(project: Research) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(history.router(build_context(project_root=project.paths.root, testing=True)))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=f"http://test/history/{project.project.id}/",
    ) as session:
        yield session


async def test_local_and_registered(
    client: httpx.AsyncClient, project: Research, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(history, "LIMIT", 1)
    results: list[str] = []
    for unit in ["USD", "EUR"]:
        run = uuid4()
        snapshot = publish(
            project,
            prepare(
                project,
                run,
                parameters={"api_key": "never-expose", "ticks": 2**54 + 1},
                metrics={
                    "cost": Metric(value=Decimal("3.000"), unit=unit, meaning="Entry commission")
                },
            ),
        )
        digest = snapshot.manifest["sha256"]
        result = await client.get(f"snapshots/{run}?digest={digest}")
        assert "never-expose" not in result.text
        assert str(2**54 + 1) in result.raise_for_status().text
        assert (await client.get(f"snapshots/{run}?digest={'0' * 64}")).status_code == 409
        page = (await client.get("results")).raise_for_status().json()
        assert len(page["rows"]) == len(results)
        async with database_connection(database_dsn(project.paths.root)) as connection:
            saved = await register(connection, project, run, digest=digest)
        results.append(saved["result_id"])
    for kind in ["snapshots", "results"]:
        page = (await client.get(kind)).raise_for_status().json()
        assert page["next_offset"] == 1
        second = (await client.get(kind + "?offset=1")).raise_for_status().json()
        assert second["next_offset"] is None and second["rows"][0]["run"] != page["rows"][0]["run"]
    pair = (await client.get(f"results/{results[0]}?other={results[1]}")).raise_for_status()
    assert "3.000 USD" in pair.text and "never-expose" not in pair.text
    assert {row["label"]: row["value"] for row in pair.json()["comparison"]}[
        "matching metric definitions"
    ] == "False"
    other = projects.initialize(project.paths, "other")
    response = await client.get(f"http://test/history/{other.id}/results/{results[0]}")
    assert response.status_code == 409
    assert (await client.get(f"results/{results[0]}?other={results[0]}")).status_code == 422


async def test_study_and_trials(project: Research, client: httpx.AsyncClient) -> None:
    pytest.importorskip("optuna")
    from forge.lab.optimization.sessions import open_study

    definition = StudyDefinition(
        schema_version=1,
        project_id=UUID(project.project.id),
        study_id=uuid4(),
        revision=1,
        objectives=(
            Objective(
                name="loss",
                revision="1",
                meaning="Absolute error",
                unit="ticks",
                direction="minimize",
            ),
        ),
        inputs=(
            Input(
                name="trades",
                dataset="synthetic@1",
                selection=StreamRequest(stream_id="fixture", kind="trades", start=1, end=10),
            ),
        ),
        partitions=(Partition(name="validation", start_ns=7, end_ns=10),),
        workload="demo@1",
        implementation="demo@1",
        evaluation="split@1",
        environment="linux@1",
        search_space="window@1",
        constraints=None,
        sampler="random@1",
        pruner=None,
        seed=5,
        concurrency=1,
        storage="sequential@1",
        trial_ceiling=3,
    )
    with open_study(project, definition) as session:
        session.optimize(lambda trial: float(trial.suggest_int("length", 2, 2)), n_trials=1)
    page = (await client.get("studies")).raise_for_status().json()
    assert page["rows"][0]["digest"] == definition.digest
    path = f"studies/{definition.study_id}?digest="
    assert (await client.get(path + "0" * 64)).status_code == 409
    page = (await client.get(path + definition.digest)).raise_for_status().json()
    assert page["rows"] == [
        dict(trial="0", state="COMPLETE", objectives="2.0", parameters="length=2")
    ]
