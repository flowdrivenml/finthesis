"""Ordinary tests never depend on the developer's tracking server."""

import pytest


@pytest.fixture(autouse=True)
def isolated_tracking(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tracking tests set their own URI after this removes the inherited one."""
    for name in ("MLFLOW_TRACKING_URI", "MLFLOW_ARTIFACT_ROOT", "MLFLOW_EXPERIMENT_NAME"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def own_reads() -> None:
    """A notebook remembers what it read; each test starts as a new one."""
    from forge.datastore import reads

    reads._session.clear()  # pyright: ignore[reportPrivateUsage]
    reads._said.clear()  # pyright: ignore[reportPrivateUsage]
