"""Ordinary tests never depend on the developer's tracking server."""

import pytest

from forge.shared import switched_off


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


@pytest.fixture
def deribit_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """For tests of the Deribit code, which is kept while Deribit is switched off.

    Only on pretend answers. ``test_switched_off.py`` checks that it stays off.
    """
    monkeypatch.setattr(switched_off, "OFF", {})
