"""Private viewer channels, process selection and independent observer lifetimes."""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from forge.historical.engine import monitor, process
from forge.historical.engine.managed import checksum
from forge.historical.normalization.execution import run_process
from forge.shared.paths import ProjectPaths


def script(path: Path, source: str) -> None:
    path.write_text(f"#!{sys.executable}\n{source}")
    path.chmod(0o700)


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ProjectPaths:
    root = tmp_path / "checkout $(false) with spaces"
    paths = ProjectPaths(root, root / "data")
    paths.bin_dir.mkdir(parents=True)
    # No desktop process can be started by this fixture.
    monkeypatch.setenv("PATH", str(paths.bin_dir))
    monkeypatch.setenv("DISPLAY", ":999")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("FINTHESIS_MONITOR_DIR", str(root / "untrusted"))
    command = """import os,sys
assert sys.argv[1:grid] == options
os.execv(sys.argv[grid], sys.argv[grid:])
"""
    for name, prefix in {
        "ghostty": ["-e"],
        "konsole": ["--separate", "-e"],
        "xdg-terminal-exec": ["--"],
    }.items():
        script(paths.bin_dir / name, f"options={prefix!r}\ngrid={len(prefix) + 1}\n" + command)
    observer = paths.bin_dir / "finthesis-normalize"
    script(
        observer,
        """import sys,os,fcntl,time,json
from pathlib import Path
assert "FINTHESIS_MONITOR_DIR" not in os.environ
if sys.argv[1:]==["--help"]:
    print("--tui")
    sys.exit(0)
assert sys.argv[1]=="--observe" and len(sys.argv)==3
folder=Path(sys.argv[2])
ready=(folder/"ready").open("w")
fcntl.flock(ready, fcntl.LOCK_EX|fcntl.LOCK_NB)
ready.write(str(os.getpid()))
ready.flush()
for _ in range(500):
    try:
        status=json.loads((folder/"status.json").read_bytes())
    except FileNotFoundError:
        break
    if status["inline"]:
        if status["state"]!="running":
            break
        (folder/"cancel").touch()
    if (folder/"detach").exists():
        break
    time.sleep(0.01)
""",
    )
    (paths.bin_dir / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "targets": {"normalize": {"sha256": checksum(observer)}}})
    )
    return paths


async def wait_viewer(session: monitor.Session, *, attached: bool = True) -> None:
    async with asyncio.timeout(3):
        while session.attached() != attached:  # noqa: ASYNC110
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal", ["ghostty", "konsole", "default"])
async def test_runtime_channel_only(paths: ProjectPaths, terminal: str) -> None:
    operation = paths.root / "operation"
    operation.mkdir()
    async with monitor.observe(paths, "pipeline", "terminal", terminal=terminal) as session:
        assert session and not session.warning and session.directory
        folder = session.directory
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        await wait_viewer(session)
        assert not (folder / ".status.tmp").exists()
        # External viewer cannot cancel the owner.
        (folder / "cancel").touch()
        for stage, arguments in [
            ("normalize", ["--batch", "job", "--result-file", "result"]),
            ("merge", ["--job", "job", "--result-file", "result"]),
            ("convert", ["--job", "job", "--run"]),
            ("convert", ["--job", "job", "--run", "--registration-result", "result"]),
        ]:
            binary = operation / f"finthesis-{stage}"
            script(binary, 'import os\nprint(os.environ.get("FINTHESIS_MONITOR_DIR","none"))')
            argv = [str(binary), *arguments]
            # A preflight cannot opt into the channel, even with an execution-shaped argv.
            assert (
                await process.check(argv, paths.root, operation, "probe")
            ).stdout.strip() == "none"
            (folder / "frame.json").write_text("stale frame")
            assert await process.supervise(argv, paths.root, operation) == (0, False)
            assert (operation / "engine-stdout.log").read_text().strip() == str(folder)
            assert not (folder / "frame.json").exists()
            status = json.loads((folder / "status.json").read_bytes())
            assert status["stage"] == stage and status["owner"] == os.getpid()
            assert status["state"] == "running"
        assert await process.supervise(
            [str(binary), "--job", "job", "--validate"], paths.root, operation
        ) == (0, False)
        assert (operation / "engine-stdout.log").read_text().strip() == "none"
        session.finish(False, "Registration failed")
        assert json.loads((folder / "status.json").read_bytes())["state"] == "failed"
    assert session.cleanup
    await session.cleanup
    await asyncio.sleep(0)
    assert not folder.exists()
    assert os.environ["FINTHESIS_MONITOR_DIR"] == str(paths.root / "untrusted")
    assert await process.supervise(argv, paths.root, operation) == (0, False)
    assert (operation / "engine-stdout.log").read_text().strip() == "none"


@pytest.mark.asyncio
async def test_reopen_only_owned_key_and_hold(paths: ProjectPaths) -> None:
    try:
        async with monitor.observe(paths, "merge", "terminal", key="run", hold=True) as session:
            assert session and session.directory
            folder = session.directory
            await wait_viewer(session)
            assert not monitor.reopen("other")
            assert monitor.reopen("run")
            (folder / "detach").touch()
            await wait_viewer(session, attached=False)
            (folder / "detach").unlink()
            assert monitor.reopen("run")
            await wait_viewer(session)
        assert json.loads((folder / "status.json").read_bytes())["state"] == "complete"
        monitor.shutdown({"another"})
        assert session.attached() and folder.exists()
    finally:
        monitor.shutdown({"run"})
    assert not folder.exists()
    assert not monitor.reopen("run")


@pytest.mark.asyncio
async def test_inline_cancel(paths: ProjectPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    async def execute() -> None:
        async with monitor.observe(paths, "normalize", "inline") as session:
            assert session and session.directory
            await asyncio.Event().wait()

    with monkeypatch.context() as tty:
        tty.setattr(sys, "stdin", Mock(isatty=lambda: True))
        tty.setattr(sys, "stdout", Mock(isatty=lambda: True))
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(asyncio.create_task(execute()), timeout=3)


@pytest.mark.asyncio
async def test_headless_disabled_bad_terminal_or_checksum(
    paths: ProjectPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with monitor.observe(paths, "merge", None) as disabled:
        assert disabled is None
    async with monitor.observe(paths, "merge", "terminal", terminal="ghostty -e") as invalid:
        assert invalid and invalid.warning and not invalid.directory
    (paths.bin_dir / "finthesis-normalize").write_text("changed")
    async with monitor.observe(paths, "merge", "terminal") as changed:
        assert changed and "managed" in changed.warning and not changed.directory
    monkeypatch.delenv("DISPLAY")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    async with monitor.observe(paths, "merge", "terminal") as unavailable:
        assert unavailable and "desktop" in unavailable.warning and not unavailable.directory


@pytest.mark.asyncio
async def test_old_verified_installation_is_nonfatal(paths: ProjectPaths) -> None:
    observer = paths.bin_dir / "finthesis-normalize"
    script(observer, 'print("--batch")')
    (paths.bin_dir / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "targets": {"normalize": {"sha256": checksum(observer)}}})
    )
    async with monitor.observe(paths, "pipeline", "terminal") as session:
        assert session and not session.directory
        assert "ft engine build normalize" in session.warning


@pytest.mark.asyncio
async def test_context_isolated_and_sync_ambient_ignored(paths: ProjectPaths) -> None:
    entered = asyncio.Barrier(2)

    async def workflow(name: str) -> Path:
        operation = paths.root / name
        operation.mkdir()
        binary = operation / "finthesis-convert"
        script(binary, 'import os\nprint(os.environ.get("FINTHESIS_MONITOR_DIR","none"))')
        argv = [str(binary), "--job", "job", "--run"]
        async with monitor.observe(paths, "convert", "terminal") as session:
            assert session and session.directory
            folder = session.directory
            await entered.wait()
            assert await process.supervise(argv, paths.root, operation) == (0, False)
            assert (operation / "engine-stdout.log").read_text().strip() == str(folder)
            assert "FINTHESIS_MONITOR_DIR" not in monitor.environment(
                argv, paths.root / "other", operation, execute=True
            )
        assert await asyncio.to_thread(run_process, argv, paths.root, operation) == (0, False)
        assert (operation / "engine-stdout.log").read_text().strip() == "none"
        return folder

    try:
        left, right = await asyncio.gather(workflow("first"), workflow("second"))
        assert left != right
    finally:
        monitor.shutdown()


def test_browser_mode_creates_directory_without_observer(paths: ProjectPaths) -> None:
    session = monitor.Session(paths, "op", False, "default", False)
    session.browser = True
    assert session.launch() is True
    assert session.directory is not None and session.directory.is_dir()
    assert session._observer is None
    assert json.loads((session.directory / "status.json").read_text())["operation"] == "op"
    session.close()
    assert session.directory is None


def test_browser_observe_registers_session_for_frame_lookup(
    paths: ProjectPaths,
) -> None:
    async def run() -> None:
        async with monitor.observe(paths, "op-1", "browser", key="op-1") as session:
            assert session is not None and session.browser
            assert monitor.session_for("op-1") is session
        await asyncio.sleep(0.1)
        assert monitor.session_for("op-1") is session  # retained for final frame

    asyncio.run(run())
