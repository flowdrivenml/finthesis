"""Isolated end-to-end verification of unified MLflow + Optuna tracking & dashboard lifecycle."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest

from forge.lab import Research, StreamRequest, projects, reactive
from forge.lab.optimization import Input, Objective, Partition, StudyDefinition
from forge.lab.optimization.sessions import open_study
from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.studio import tracking


def _make_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return root


def _sample_definition(project_id: str, study_id: str) -> StudyDefinition:
    return StudyDefinition(
        schema_version=1,
        project_id=UUID(project_id),
        study_id=UUID(study_id),
        revision=1,
        objectives=(
            Objective(
                name="score",
                revision="1",
                direction="maximize",
                unit="pts",
                meaning="test score",
            ),
        ),
        inputs=(
            Input(
                name="data",
                dataset="sample@1",
                selection=StreamRequest(stream_id="s1", kind="trades"),
            ),
        ),
        partitions=(Partition(name="train", start_ns=0, end_ns=10),),
        workload="w@1",
        implementation="impl@1",
        evaluation="eval@1",
        environment="standard@1",
        search_space="space@1",
        constraints=None,
        sampler="tpe@1",
        pruner=None,
        seed=42,
        concurrency=1,
        storage="sequential@1",
        trial_ceiling=10,
    )


def test_unified_storage_and_diagnostics(tmp_path: Path) -> None:
    root = _make_workspace(tmp_path)
    ctx = build_context(project_root=root, testing=True)
    env = tracking.notebook_env(ctx)
    assert (
        env["MLFLOW_TRACKING_URI"] == f"sqlite:///{root.resolve()}/data/tracking/testing/mlflow.db"
    )
    assert env["MLFLOW_ARTIFACT_ROOT"].startswith("file://")
    assert "FINTHESIS_OPTUNA_STORAGE" not in env
    assert Path(env["FINTHESIS_TRACKING_DIR"]).is_dir()

    # Testing and production roots are strictly isolated
    prod_ctx = build_context(project_root=root, testing=False)
    assert tracking.tracking_root(ctx) != tracking.tracking_root(prod_ctx)

    sup = tracking.TrackingSupervisor(ctx)
    diag = sup.diagnostics()
    by_name = {e.name: e for e in diag.entries}
    assert by_name["Optuna"].kind == "library"
    assert by_name["Optuna"].status is None
    assert by_name["MLflow"].kind == "service"
    assert by_name["Optuna Dashboard"].kind == "service"

    # Missing dotted module handled gracefully
    missing = tracking._package_info("nonexistent", "missing_parent.child", "library")
    assert not missing.installed and missing.version is None


def test_minimal_blank_notebook_has_no_bloat() -> None:
    templates = {d.template.name: body for d, body in reactive.inventory()}
    blank_src = templates["blank"].decode().split("\0")[0]
    for banned in ("polars", "altair", "mlflow", "optuna", "provenance", "Observations"):
        assert banned not in blank_src.lower()
    explore_src = templates["exploration"].decode().split("\0")[0]
    assert "research_project" in explore_src and "Observations" not in explore_src
    opt_src = templates["optimize"].decode().split("\0")[0]
    assert "run_button" in opt_src and "example-study" not in opt_src


def test_managed_study_auto_mlflow_tracking_and_extra_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mlflow
    from mlflow.tracking import MlflowClient

    root = _make_workspace(tmp_path)
    ctx = build_context(project_root=root, testing=True)
    proj = projects.initialize(ctx.paths, "alpha")
    research = Research.open(proj.id, root=root, data_root=ctx.paths.data_root)
    paths = tracking.ensure_storage_dirs(ctx)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", paths.mlflow_uri)
    monkeypatch.setenv("MLFLOW_ARTIFACT_ROOT", paths.artifact_root)

    sid = str(uuid4())
    defn = _sample_definition(proj.id, sid)

    with open_study(research, defn) as session:

        def objective(trial: object) -> float:
            t = trial  # type: ignore[assignment]
            x = t.suggest_float("x", -1.0, 1.0)  # type: ignore[attr-defined]
            # Extra metric attaches to the active trial run (no duplicate run!)
            mlflow.log_metric("abs_x", abs(x))
            return float(-((x - 0.25) ** 2))

        session.optimize(objective, n_trials=3, experiment_name="alpha-exp")
        summary = session.summary()
        assert summary["completed"] == 3
        assert "best_value" in summary and "best_params" in summary
        digest = defn.digest

    # Resume executes only new trials; no duplicates
    with open_study(research, defn, resume_digest=digest) as session:
        session.optimize(
            lambda t: float(-(t.suggest_float("x", -1.0, 1.0) ** 2)),
            n_trials=1,
            experiment_name="alpha-exp",
        )
        assert session.summary()["completed"] == 4

    client = MlflowClient(tracking_uri=paths.mlflow_uri)
    exp = client.get_experiment_by_name("alpha-exp")
    assert exp is not None
    assert exp.artifact_location == paths.artifact_root
    runs = client.search_runs(experiment_ids=[exp.experiment_id])
    assert len(runs) == 4
    trial_numbers = {r.data.tags["finthesis.trial_number"] for r in runs}
    assert trial_numbers == {"0", "1", "2", "3"}
    assert all("score" in r.data.metrics for r in runs)
    assert any("abs_x" in r.data.metrics for r in runs)

    # Managed study discovery finds it without scanning arbitrary .db files
    studies = tracking.list_managed_studies(ctx, project_id=proj.id)
    assert len(studies) == 1
    assert studies[0].trials == 4
    assert studies[0].project_name == "alpha"

    # Snapshot backup produces a valid read-only copy without touching live DB
    live_db = tracking._study_db_path(research, sid)
    snap_db = tmp_path / "snap.db"
    tracking._backup_sqlite(live_db, snap_db)
    with sqlite3.connect(snap_db) as conn:
        count = conn.execute("SELECT COUNT(*) FROM trials").fetchone()[0]
    assert count == 4


def test_mlflow_loopback_server_reuse_and_shutdown(tmp_path: Path) -> None:
    root = _make_workspace(tmp_path)
    ctx = build_context(project_root=root, testing=True)
    sup = tracking.TrackingSupervisor(ctx)
    try:
        first = sup.start_mlflow()
        assert first.state == "ready", first.message
        assert first.url is not None and first.url.startswith("http://127.0.0.1:")
        # Reuses existing healthy instance
        second = sup.start_mlflow()
        assert second.pid == first.pid and second.url == first.url
        resp = httpx.get(first.url + "/health", timeout=5.0)
        assert resp.status_code == 200
    finally:
        stopped = sup.stop_mlflow()
        assert stopped.state == "stopped"
    # Invalid study id raises clean error
    with pytest.raises((FinThesisError, ValueError)):
        sup.start_optuna_study(project_id="missing", study_id="not-a-uuid")
