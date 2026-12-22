import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from forge.shared.errors import FinThesisError
from forge.studio import doctor


def _run_smoke(effects):
    """Run smoke() with mocked subprocesses; return (mock, cwds seen during execution)."""
    cwds = []
    remaining = iter(effects)

    def fake_run(*args, **kwargs):
        cwds.append(kwargs["cwd"])
        assert Path(kwargs["cwd"]).is_dir()
        effect = next(remaining)
        if isinstance(effect, BaseException):
            raise effect
        return effect

    with patch.object(doctor.subprocess, "run", side_effect=fake_run) as run:
        doctor.smoke()
    return run, cwds


def test_both_probes_succeed_and_temp_dir_removed():
    run, cwds = _run_smoke([None, None])
    assert run.call_count == 2
    assert all(
        call.kwargs["check"] and call.kwargs["capture_output"] for call in run.call_args_list
    )
    assert len(cwds) == 2 and cwds[0] == cwds[1]
    assert not Path(cwds[0]).exists()


@pytest.mark.parametrize(
    ("index", "name", "remediation"),
    [
        (0, "marimo", "marimo, polars and pyarrow"),
        (1, "Jupyter notebook kernel", "finthesis-research kernel"),
    ],
)
def test_probe_execution_failure_identifies_probe(index, name, remediation):
    effects = [None, None]
    effects[index] = subprocess.CalledProcessError(3, "python", output="SECRET", stderr="SECRET")
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke(effects)
    message = str(excinfo.value)
    assert name in message and "exit status 3" in message and remediation in message
    assert "SECRET" not in message and excinfo.value.__cause__ is None


@pytest.mark.parametrize(("index", "name"), [(0, "marimo"), (1, "Jupyter notebook kernel")])
def test_probe_timeout_identifies_probe(index, name):
    effects = [None, None]
    effects[index] = subprocess.TimeoutExpired("python", 60)
    with pytest.raises(FinThesisError, match=f"Disposable {name} check timed out after 60 seconds"):
        _run_smoke(effects)


def test_jupyter_cell_timeout_distinguished_from_execution_failure():
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke([None, subprocess.CalledProcessError(42, "python")])
    message = str(excinfo.value)
    assert "Jupyter notebook kernel" in message
    assert "timed out during cell execution after 30 seconds" in message
    assert "exit status 42" not in message


def test_cell_timeout_exit_code_only_special_for_jupyter():
    with pytest.raises(FinThesisError, match=r"Disposable marimo check failed \(exit status 42\)"):
        _run_smoke([subprocess.CalledProcessError(42, "python")])


@pytest.mark.parametrize(
    ("returncode", "expected"),
    [(-9, "SIGKILL (signal 9)"), (-15, "SIGTERM (signal 15)"), (-99, "99")],
)
def test_signal_termination_reported_by_name(returncode, expected):
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke([subprocess.CalledProcessError(returncode, "python")])
    message = str(excinfo.value)
    assert "marimo" in message and f"terminated by signal {expected}" in message
    assert f"exit status {returncode}" not in message


def test_process_creation_failure():
    with pytest.raises(FinThesisError, match=r"Disposable marimo check could not be launched"):
        _run_smoke([FileNotFoundError("SECRET-PATH")])


def test_temp_dir_removed_on_failure():
    cwds = []

    def fake_run(*args, **kwargs):
        cwds.append(kwargs["cwd"])
        raise subprocess.CalledProcessError(1, "python")

    with (
        patch.object(doctor.subprocess, "run", side_effect=fake_run),
        pytest.raises(FinThesisError),
    ):
        doctor.smoke()
    assert cwds and not Path(cwds[0]).exists()


def test_sensitive_subprocess_output_remains_private():
    error = subprocess.CalledProcessError(
        2, "python", output=b"token=SECRET /home/private/path", stderr=b"SECRET"
    )
    with pytest.raises(FinThesisError) as excinfo:
        _run_smoke([error])
    assert "SECRET" not in str(excinfo.value)
    assert "/home/private" not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
