"""Lifecycle management: verified identity, graceful stop, notebook discovery."""

import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from forge.shared.ownership import acquire_file_lock
from forge.studio import lifecycle


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def fake_studio(tmp_path: Path, *, testing: bool = False) -> subprocess.Popen:
    """A disposable process whose argv looks like a Studio launch."""
    return subprocess.Popen(
        [
            "ft",
            "-c",
            "import time; time.sleep(60)",
            "studio",
            "--testing" if testing else "--production",
        ],
        executable=sys.executable,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def record_for(
    root: Path, proc: subprocess.Popen, *, testing: bool = False, port: int = 49999
) -> Path:
    folder = lifecycle.state_folder(root, testing)
    lifecycle.write_record(
        folder,
        pid=proc.pid,
        port=port,
        environment="testing" if testing else "production",
        project_root=root,
        data_root=root / "data",
    )
    return folder


def fake_notebook(
    tmp_path: Path, root: Path, *, testing: bool = False, editor: str = "jupyter"
) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(
        FINTHESIS_PROJECT_ROOT=str(root),
        FINTHESIS_RESEARCH_PROJECT_DIR=str(root / "projects" / "demo"),
        FINTHESIS_RESEARCH_REGISTRY=("testing:" if testing else "production:") + "registry-1",
    )
    if editor == "marimo":
        args = [
            "marimo",
            "-c",
            "import time; time.sleep(60)",
            str(root / "projects" / "demo" / "notebooks" / "analysis.py"),
        ]
    else:
        args = ["jupyter-lab", "-c", "import time; time.sleep(60)"]
    return subprocess.Popen(
        args,
        executable=sys.executable,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def test_status_stopped_when_nothing_runs(home: Path, tmp_path: Path) -> None:
    report = lifecycle.status(tmp_path, False)
    assert report["state"] == "stopped"
    assert report["pid"] is None
    assert report["notebooks"] == []


def test_status_running_and_stop(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proc = fake_studio(tmp_path)
    try:
        folder = record_for(tmp_path, proc)
        with acquire_file_lock(folder / "owner"):
            monkeypatch.setattr(lifecycle, "ready", lambda port: False)
            unreachable = lifecycle.status(tmp_path, False)
            assert unreachable["state"] == "unreachable"
            assert "ft studio restart" in unreachable["advice"]
            monkeypatch.setattr(lifecycle, "ready", lambda port: True)
            report = lifecycle.status(tmp_path, False)
            assert report["state"] == "running"
            assert report["pid"] == proc.pid
            assert report["port"] == 49999
            assert report["blocking_locks"] == [str(folder / "owner")]
        monkeypatch.setattr(lifecycle, "answering", lambda port: False)
        result = lifecycle.stop_studio(tmp_path, False, timeout=5)
        assert result["stopped"] is True
        assert proc.wait(timeout=5) == -signal.SIGTERM
        assert not lifecycle.record_path(folder).exists()
    finally:
        proc.kill()
        proc.wait()


def test_lock_without_record_is_starting(home: Path, tmp_path: Path) -> None:
    folder = lifecycle.state_folder(tmp_path, True)
    folder.mkdir(parents=True, mode=0o700)
    with acquire_file_lock(folder / "owner"):
        report = lifecycle.status(tmp_path, True)
    assert report["state"] == "starting"
    assert "ft studio status --testing" in report["advice"]


def test_closed_connections_do_not_hold_the_port() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert not lifecycle.port_free(port)
        client = socket.create_connection(("127.0.0.1", port))
        accepted, _ = listener.accept()
        accepted.close()  # The server closes first, leaving TIME_WAIT behind.
        client.close()
    assert lifecycle.port_free(port)


def test_stop_is_idempotent(home: Path, tmp_path: Path) -> None:
    assert lifecycle.stop_studio(tmp_path, False, timeout=2)["stopped"] is True
    assert lifecycle.stop(tmp_path, False, timeout=2)["stopped"] is True


def test_suspended_studio_is_resumed_and_stopped(home: Path, tmp_path: Path) -> None:
    proc = fake_studio(tmp_path)
    try:
        folder = record_for(tmp_path, proc)
        with acquire_file_lock(folder / "owner"):
            os.kill(proc.pid, signal.SIGSTOP)
            assert lifecycle.status(tmp_path, False)["state"] == "suspended"
        result = lifecycle.stop_studio(tmp_path, False, timeout=5)
        assert result["stopped"] is True
        assert result["state_before"] == "suspended"
        assert proc.wait(timeout=5) == -signal.SIGTERM
    finally:
        try:
            os.kill(proc.pid, signal.SIGCONT)
        except ProcessLookupError:
            pass
        proc.kill()
        proc.wait()


def test_stale_record_is_not_signalled(home: Path, tmp_path: Path) -> None:
    proc = fake_studio(tmp_path)
    try:
        folder = record_for(tmp_path, proc)
        # Corrupt the start time: identity no longer matches.
        import json

        record = json.loads(lifecycle.record_path(folder).read_text())
        record["starttime"] = (record["starttime"] or 0) + 1
        lifecycle.record_path(folder).write_text(json.dumps(record))
        assert lifecycle.verify_studio(folder, tmp_path, False) is None
        result = lifecycle.stop_studio(tmp_path, False, timeout=2)
        assert result["stopped"] is False
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


def test_dead_pid_record_is_cleaned(home: Path, tmp_path: Path) -> None:
    proc = fake_studio(tmp_path)
    folder = record_for(tmp_path, proc)
    proc.kill()
    proc.wait()
    assert lifecycle.status(tmp_path, False)["state"] == "stopped"
    assert lifecycle.stop_studio(tmp_path, False, timeout=2)["stopped"] is True
    assert not lifecycle.record_path(folder).exists()


def test_notebook_discovery_and_stop(home: Path, tmp_path: Path) -> None:
    proc = fake_notebook(tmp_path, tmp_path)
    unrelated = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        found = lifecycle.discover_notebooks(tmp_path, False)
        assert [item.pid for item in found] == [proc.pid]
        assert found[0].editor == "jupyter"
        results = lifecycle.stop_notebooks(tmp_path, False, timeout=5)
        assert len(results) == 1
        assert results[0]["pid"] == proc.pid
        assert results[0]["editor"] == "jupyter"
        assert results[0]["stopped"] is True
        assert proc.wait(timeout=5) == -signal.SIGTERM
        assert unrelated.poll() is None
    finally:
        proc.kill()
        unrelated.kill()
        proc.wait()
        unrelated.wait()


def test_marimo_notebook_location(home: Path, tmp_path: Path) -> None:
    proc = fake_notebook(tmp_path, tmp_path, editor="marimo")
    try:
        found = lifecycle.discover_notebooks(tmp_path, False)
        assert len(found) == 1
        assert found[0].editor == "marimo"
        assert found[0].notebook == str(
            tmp_path / "projects" / "demo" / "notebooks" / "analysis.py"
        )
    finally:
        proc.kill()
        proc.wait()


def test_environment_isolation(home: Path, tmp_path: Path) -> None:
    proc = fake_notebook(tmp_path, tmp_path, testing=True)
    try:
        assert lifecycle.discover_notebooks(tmp_path, False) == []
        assert [item.pid for item in lifecycle.discover_notebooks(tmp_path, True)] == [proc.pid]
    finally:
        proc.kill()
        proc.wait()


def test_other_checkout_isolation(home: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    proc = fake_notebook(tmp_path, other)
    try:
        assert lifecycle.discover_notebooks(tmp_path, False) == []
    finally:
        proc.kill()
        proc.wait()


def test_stop_all_covers_both_environments(home: Path, tmp_path: Path) -> None:
    procs = [fake_notebook(tmp_path, tmp_path, testing=env) for env in (False, True)]
    try:
        report = lifecycle.stop(tmp_path, False, all_environments=True, timeout=5)
        assert report["stopped"] is True
        assert len(report["notebooks"]) == 2
        for proc in procs:
            assert proc.wait(timeout=5) == -signal.SIGTERM
    finally:
        for proc in procs:
            proc.kill()
            proc.wait()


def test_cli_status_and_stop_json(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import argparse

    from forge.cli.commands import studio as studio_cli
    from forge.startup.context import build_context

    parser = argparse.ArgumentParser()
    parser.add_argument("--json", dest="as_json", action="store_true")
    studio_cli.configure(parser)
    context = build_context(project_root=Path(__file__).resolve().parents[4], testing=False)
    assert studio_cli.run(parser.parse_args(["--json", "status"]), context) == 0
    assert '"state": "stopped"' in capsys.readouterr().out
    assert studio_cli.run(parser.parse_args(["stop"]), context) == 0
    assert "Studio (production): stopped" in capsys.readouterr().out


def test_shutdown_is_not_reported_as_a_hang(home: Path, tmp_path: Path) -> None:
    proc = fake_studio(tmp_path)
    try:
        folder = record_for(tmp_path, proc)
        lifecycle.mark_stopping(folder, proc.pid)
        with acquire_file_lock(folder / "owner"):
            report = lifecycle.status(tmp_path, False)
        assert report["state"] == "stopping"
        assert "finish closing" in report["advice"]
    finally:
        proc.kill()
        proc.wait()


def test_failed_testing_restart_never_suggests_stopping_production(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import argparse

    from forge.cli.commands import studio as studio_cli
    from forge.shared.errors import FinThesisError
    from forge.startup.context import build_context

    parser = argparse.ArgumentParser()
    studio_cli.configure(parser)
    root = Path(__file__).resolve().parents[4]
    context = build_context(project_root=root, testing=True)
    monkeypatch.setattr(
        lifecycle, "stop", lambda *_, **__: {"stopped": False, "studios": [{"remaining": []}]}
    )
    with pytest.raises(FinThesisError) as error:
        studio_cli.run(parser.parse_args(["restart", "--testing"]), context)
    assert f"ft studio stop --force --testing from {root}" in str(error.value)
