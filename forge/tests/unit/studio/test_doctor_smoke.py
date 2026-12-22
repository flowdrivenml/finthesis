import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from forge.shared.errors import FinThesisError
from forge.studio import doctor

CREATED: list[Path] = []


class _RecordingTemporaryDirectory:
    """Real temporary directory that records its path for cleanup assertions."""

    def __init__(self, *, prefix=None):
        self.path = Path(tempfile.mkdtemp(prefix=prefix))
        CREATED.append(self.path)

    def __enter__(self):
        return str(self.path)

    def __exit__(self, *exc):
        shutil.rmtree(self.path, ignore_errors=True)
        return False


def _run_smoke(run_side_effect):
    CREATED.clear()
    with (
        patch.object(doctor, "TemporaryDirectory", _RecordingTemporaryDirectory),
        patch.object(doctor.subprocess, "run", side_effect=run_side_effect) as run,
    ):
        doctor.smoke()
    return CREATED[0], run


def test_both_probes_succeed():
    path, run = _run_smoke([None, None])
    assert run.call_count == 2
    assert all(
        call.kwargs["check"] and call.kwargs["capture_output"] for call in run.call_args_list
    )
    assert not path.exists()


@pytest.mark.parametrize(
    ("index", "name", "remediation"),
    [
        (0, "marimo", "marimo, polars and pyarrow"),
        (1, "Jupyter notebook kernel", "finthesis-research kernel"),
    ],
)
def test_probe_execution_failure_identifies_probe(index, name, remediation):
    effects = [None, None]
    effects[index] = subprocess.CalledProcessError(
        3, "python", output="SECRET-OUTPUT", stderr="SECRET"
    )
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke(effects)
    message = str(excinfo.value)
    assert name in message and "exit status 3" in message and remediation in message
    assert "SECRET" not in message and "SECRET" not in repr(excinfo.value.__cause__)


@pytest.mark.parametrize(("index", "name"), [(0, "marimo"), (1, "Jupyter notebook kernel")])
def test_probe_timeout_identifies_probe(index, name):
    effects = [None, None]
    effects[index] = subprocess.TimeoutExpired("python", 60)
    with pytest.raises(FinThesisError, match=f"Disposable {name} check timed out after 60 seconds"):
        _run_smoke(effects)


def test_process_creation_failure():
    with pytest.raises(FinThesisError, match=r"Disposable marimo check could not be launched"):
        _run_smoke([FileNotFoundError("SECRET-PATH")])


def test_temporary_resources_cleaned_up_on_failure():
    with pytest.raises(FinThesisError):
        _run_smoke([subprocess.CalledProcessError(1, "python")])
    # _run_smoke raises before returning; verify via a fresh recording run below.
    CREATED.clear()
    with (
        patch.object(doctor, "TemporaryDirectory", _RecordingTemporaryDirectory),
        patch.object(
            doctor.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "python")
        ),
    ):
        with pytest.raises(FinThesisError):
            doctor.smoke()
    assert not CREATED[0].exists()


def test_sensitive_subprocess_output_remains_private():
    error = subprocess.CalledProcessError(
        2, "python", output=b"token=SECRET /home/private/path", stderr=b"SECRET"
    )
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke([error])
    assert "SECRET" not in str(excinfo.value)
    assert "/home/private" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
