"""Transactional registration of a real published snapshot under the test guard."""

import sqlite3
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from forge.lab import Research, projects
from forge.lab.projects.migration import migrate
from forge.lab.tracking import Metric, prepare, publish, registry
from forge.shared.paths import ProjectPaths


async def _project(database: registry.Connection, tmp_path: Path) -> Research:
    await database.execute("PRAGMA busy_timeout=2000")
    await database.execute("SELECT 1 FROM research_results LIMIT 0")
    (tmp_path / "engine").mkdir()
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    proj = projects.initialize(ProjectPaths.resolve(root=tmp_path), "liquidity")
    return Research.open(proj.id, root=tmp_path)


@pytest.mark.database
@pytest.mark.asyncio
async def test_registration(database: registry.Connection, tmp_path: Path) -> None:
    project = await _project(database, tmp_path)
    proj = project.project
    run = uuid4()
    source = tmp_path / "sample"
    source.write_text("test")
    prepared = prepare(
        project,
        run,
        metrics={"fee": Metric(value=Decimal("1.000"), unit="USD", meaning="Entry commission")},
        artifacts={"notes": source},
    )
    snapshot = publish(project, prepared)
    digest = snapshot.manifest["sha256"]
    with pytest.raises(ValueError, match="digest"):
        await project.register_result(database, run, digest="wrong")
    assert await registry.results(database, UUID(proj.id)) == []
    with pytest.raises(RuntimeError):
        async with database.transaction():
            await project.register_result(database, run, digest=digest)
            raise RuntimeError
    assert await registry.results(database, UUID(proj.id)) == []
    saved = await project.register_result(database, run, digest=digest)
    first = UUID(saved["result_id"])
    assert saved["payload"]["metrics"]["fee"]["value"] == dict(type="Decimal", value="1.000")
    assert await project.register_result(database, run, digest=digest) == saved
    with pytest.raises(ValueError, match="Conflicting"):
        await project.register_result(database, run, digest=digest, environment={"x": "2"})
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction():
            await database.execute("DELETE FROM research_results WHERE result_id=?", (first,))
    (snapshot.directory / "artifacts/notes").write_text("different")
    with pytest.raises(ValueError, match="Corrupt"):
        await project.register_result(database, run, digest=digest)
    assert (await registry.detail(database, first))["payload"] == saved["payload"]
    other = uuid4()
    snapshot2 = publish(
        project,
        prepare(
            project,
            other,
            metrics={"fee": Metric(value=12, unit="EUR", meaning="Entry commission")},
        ),
    )
    second = await project.register_result(
        database, other, digest=snapshot2.manifest["sha256"], reproduced_from=first
    )
    assert len(await registry.results(database, UUID(proj.id), limit=1, offset=1)) == 1
    comparison = await registry.compare(database, first, UUID(second["result_id"]))
    assert not comparison["matching_metric_definitions"]
    assert comparison["differences"]["artifacts"] == ["notes"]
    assert not comparison["independently_verified"]
    assert "inputs" in comparison["missing_evidence"]


@pytest.mark.database
@pytest.mark.asyncio
@pytest.mark.parametrize("upgrade", [False, True])
async def test_selected_registration(
    database: registry.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, upgrade: bool
) -> None:
    pytest.importorskip("optuna")
    from forge.lab import StreamRequest
    from forge.lab.optimization import Input, Objective, Partition, StudyDefinition
    from forge.lab.optimization.sessions import open_study

    project = await _project(database, tmp_path)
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
    run = uuid4()
    snapshot = publish(
        project,
        prepare(
            project, run, metrics={"fee": Metric(value=1, meaning="Entry commission", unit="ticks")}
        ),
    )
    with open_study(project, definition) as session:
        session.optimize(lambda trial: float(trial.suggest_int("x", 2, 2)), n_trials=1)
        selection = session.selection(0, method="minimum loss")
        session.optimize(lambda _: 1.0, n_trials=1)
    registered = await project.register_result(
        database, run, digest=snapshot.manifest["sha256"], selection=selection
    )
    if upgrade:
        # Exercise the previous path layout with real trial storage, a checksummed snapshot
        # and a registered result. Moving the directories must preserve all three.
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        old = tmp_path / "workspace"
        old.mkdir()
        (tmp_path / "research/.experiments").rename(old / "experiments")
        (tmp_path / "research").rename(old / "research")
        assert len(migrate(tmp_path)) == 2
        project = Research.open(project.project.id, root=tmp_path)
        assert not old.exists()
    with open_study(project, definition, resume_digest=definition.digest) as session:
        session.optimize(lambda _: 1.0, n_trials=1)
        later = session.selection(0, method="minimum loss")
    saved = await registry.detail(database, UUID(registered["result_id"]))
    assert saved["payload"]["selection"] == selection.model_dump(mode="json")
    assert saved["payload"]["selection"]["completed"] == 1 and later.completed == 3
    assert saved["payload"]["trial_observation"] == {
        "status": "observed",
        "baseline_digest": definition.digest,
        "completed": 2,
    }
    # The original request keeps its original count after the third trial.
    assert (
        await project.register_result(
            database, run, digest=snapshot.manifest["sha256"], selection=selection
        )
        == registered
    )
    assert saved["payload"]["selection"]["objectives"] == [2.0]
    with pytest.raises(ValueError, match="Conflicting"):
        await project.register_result(
            database, run, digest=snapshot.manifest["sha256"], selection=later
        )
