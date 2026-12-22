"""Isolated end-to-end verification of optional MLflow + Optuna tracking integration."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.studio import tracking


def test_tracking_status_and_path_validation(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()

    ctx = build_context(project_root=root, testing=True)
    supervisor = tracking.TrackingSupervisor(ctx)
    status = supervisor.status()

    assert status.environment == "testing"
    assert str(root / "data/tracking/testing") == status.paths.root
    assert status.mlflow.state == "stopped"
    assert status.optuna_dashboard.state == "stopped"
    names = {pkg.name: pkg for pkg in status.packages}
    assert {"mlflow", "optuna", "optuna-integration", "optuna-dashboard"} <= set(names)

    # Ensure _package_info handles dotted names whose parent module is absent.
    missing = tracking._package_info("nonexistent-pkg", "definitely_missing_pkg.submod")
    assert not missing.installed and missing.version is None

    # Reject paths outside the workspace
    outside = tmp_path / "evil.db"
    outside.touch()
    with pytest.raises(FinThesisError, match="inside this workspace"):
        supervisor.start_optuna(str(outside))


def test_optuna_mlflow_callback_roundtrip_and_notebook_env(tmp_path: Path) -> None:
    optuna = pytest.importorskip("optuna")
    mlflow = pytest.importorskip("mlflow")
    from optuna_integration.mlflow import MLflowCallback

    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()

    ctx = build_context(project_root=root, testing=True)
    env_vars = tracking.notebook_env(ctx)
    assert "MLFLOW_TRACKING_URI" in env_vars
    assert "MLFLOW_ARTIFACT_ROOT" in env_vars
    assert "FINTHESIS_OPTUNA_STORAGE" in env_vars

    paths = tracking.ensure_storage_dirs(ctx)
    callback = MLflowCallback(
        tracking_uri=paths.mlflow_uri,
        metric_name="score",
        create_experiment=True,
    )

    def objective(trial: object) -> float:
        t = trial  # type: ignore[assignment]
        x = t.suggest_float("x", -2.0, 2.0)  # type: ignore[attr-defined]
        return float(-(x - 0.5) ** 2)

    study = optuna.create_study(
        study_name="pytest-study",
        storage=paths.optuna_uri,
        direction="maximize",
        load_if_exists=True,
    )
    study.optimize(objective, n_trials=3, callbacks=[callback])

    assert len(study.trials) == 3
    assert Path(paths.optuna_db).is_file()
    assert Path(paths.mlflow_db).is_file()

    client = mlflow.tracking.MlflowClient(tracking_uri=paths.mlflow_uri)
    exp = client.get_experiment_by_name("pytest-study")
    assert exp is not None
    runs = client.search_runs(experiment_ids=[exp.experiment_id])
    assert len(runs) == 3
    assert all("score" in r.data.metrics for r in runs)
    assert all("x" in r.data.params for r in runs)


def test_mlflow_loopback_server_start_and_stop(tmp_path: Path) -> None:
    pytest.importorskip("mlflow")

    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()

    ctx = build_context(project_root=root, testing=True)
    supervisor = tracking.TrackingSupervisor(ctx)
    try:
        started = supervisor.start_mlflow()
        assert started.state == "ready", started.message
        assert started.url is not None and started.url.startswith("http://127.0.0.1:")
        resp = httpx.get(started.url + "/health", timeout=5.0)
        assert resp.status_code == 200
    finally:
        stopped = supervisor.stop_mlflow()
        assert stopped.state == "stopped"
