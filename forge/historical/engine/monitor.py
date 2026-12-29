"""Ephemeral views of one managed workflow. Observers never own Engine processes."""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import AsyncGenerator
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from forge.archives.files import disk
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

type Mode = Literal["terminal", "inline", "browser"]
type State = Literal["running", "complete", "failed", "cancelled"]
_KEY = "FINTHESIS_MONITOR_DIR"
_current: ContextVar[Session | None] = ContextVar("engine_observer", default=None)
_sessions: dict[str, Session] = {}
_lock = threading.Lock()


def terminal_command(preference: str) -> list[str]:
    """Only allow terminal adapters with a structured argv execution interface."""
    if sys.platform != "darwin" and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return []
    choices = {
        "ghostty": ["-e"],
        "konsole": ["--separate", "-e"],
        "xdg-terminal-exec": ["--"],
        "x-terminal-emulator": ["-e"],
        "gnome-terminal": ["--"],
        "xterm": ["-e"],
    }
    names = {
        "default": (
            "xdg-terminal-exec",
            "x-terminal-emulator",
            "konsole",
            "ghostty",
            "gnome-terminal",
            "xterm",
        ),
        "ghostty": ("ghostty",),
        "konsole": ("konsole",),
    }
    for name in names.get(preference, ()):
        if binary := shutil.which(name):
            return [os.path.abspath(binary), *choices[name]]
        if sys.platform == "darwin" and name == "ghostty":
            binary = "/Applications/Ghostty.app/Contents/MacOS/ghostty"
            if os.access(binary, os.X_OK):
                return [binary, "-e"]
    return []


def _clean(text: str) -> str:
    return "".join(c for c in text[:240] if c.isprintable())


def child_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop(_KEY, None)
    return env


@dataclass
class Session:
    paths: ProjectPaths
    operation: str
    inline: bool
    terminal: str
    hold: bool
    directory: Path | None = None
    warning: str = ""
    stage: str = "preparing"
    state: State = "running"
    message: str = ""
    browser: bool = False
    nav_viewer: int = 0
    nav_sequence: int = 0
    nav_recent: list[int] = field(default_factory=list)
    nav_engine: int = 0
    _observer: subprocess.Popen[bytes] | None = None
    cleanup: asyncio.Task[None] | None = None

    def publish(self) -> None:
        if self.directory is None:
            return
        status = {
            "operation": _clean(self.operation),
            "stage": self.stage,
            "state": self.state,
            "message": _clean(self.message),
            "owner": os.getpid(),
            "hold": self.hold,
            "inline": self.inline,
        }
        try:
            temporary = self.directory / ".status.tmp"
            temporary.write_text(json.dumps(status), encoding="utf-8")
            temporary.replace(self.directory / "status.json")
        except OSError:
            self.warning = "Cannot update the native monitor. Workflow execution is independent."

    # Native navigation codes mirror engine/src/tui/frames.rs NAVIGATION.
    NAVIGATION_CODES = {
        "up": 0,
        "down": 1,
        "page_up": 2,
        "page_down": 3,
        "home": 4,
        "end": 5,
        "tab": 6,
        "enter": 7,
        "d": 8,
        "D": 9,
        "?": 10,
        "a": 11,
        "backspace": 12,
    }

    def navigate(self, action: str, engine: int) -> bool:
        """Write one whitelisted navigation event atomically, like the observer."""
        code = self.NAVIGATION_CODES.get(action)
        if code is None or self.directory is None or engine <= 0:
            return False
        if self.nav_engine != engine:
            self.nav_engine = engine
            self.nav_viewer = os.getpid()
            self.nav_sequence = 0
            self.nav_recent = []
        if len(self.nav_recent) == 32:
            self.nav_recent.pop(0)
        self.nav_recent.append(code)
        self.nav_sequence += 1
        payload = json.dumps(
            {
                "engine": engine,
                "viewer": self.nav_viewer,
                "sequence": self.nav_sequence,
                "recent": self.nav_recent,
            }
        ).encode()
        try:
            temporary = self.directory / f".navigation.{os.getpid()}"
            temporary.write_bytes(payload)
            temporary.chmod(0o600)
            temporary.replace(self.directory / "navigation")
        except OSError:
            return False
        return True

    def finish(self, success: bool, message: str = "") -> None:
        """Report the application outcome, including verification and registration."""
        if self.state == "running":
            if not success and message in {"cancelled", "interrupted"}:
                self.state = "cancelled"
            else:
                self.state = "complete" if success else "failed"
            self.message = message
            self.publish()

    def attached(self) -> bool:
        directory = self.directory
        if directory is None:
            return False
        # The observer holds the lock for its lifetime. Never signal a PID from a file.
        try:
            with (directory / "ready").open("rb") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except OSError:
            pass
        return False

    def launch(self) -> bool:
        from forge.historical.engine.managed import resolve

        if self.browser:
            # Browser mode enables frame generation only. No observer process
            # is launched; Studio reads frame.json directly.
            if self.directory is None:
                self.directory = Path(tempfile.mkdtemp(prefix="finthesis-monitor-"))
                self.publish()
            return True
        if self.attached():
            return True
        if self.inline:
            if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.getenv("TERM") == "dumb":
                self.warning = "The inline monitor requires interactive terminal input and output."
                return False
            prefix: list[str] = []
        else:
            prefix = terminal_command(self.terminal)
            if not prefix:
                self.warning = (
                    "No supported desktop terminal is available. The operation can continue."
                )
                return False
        self.warning = ""
        try:
            binary = resolve(self.paths)
            # Old installations can still have valid checksums without monitor support.
            help_text = subprocess.run(
                [str(binary), "--help"],
                cwd=self.paths.root,
                env=child_environment(),
                timeout=2,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
            )
            if help_text.returncode or b"--tui" not in help_text.stdout:
                self.warning = (
                    "The managed Engine lacks native monitoring. Run ft engine build normalize."
                )
                return False
            directory = self.directory
            if directory is None:
                # A concurrent shutdown during a slow reopen is final.
                if self._observer is not None:
                    return False
                directory = Path(tempfile.mkdtemp(prefix="finthesis-monitor-"))
                self.directory = directory
                self.publish()
            io = None if self.inline else subprocess.DEVNULL
            self._observer = subprocess.Popen(
                [*prefix, str(binary), "--observe", str(directory)],
                cwd=self.paths.root,
                env=child_environment(),
                start_new_session=not self.inline,
                stdin=io,
                stdout=io,
                stderr=io,
            )
            # Some desktop clients exit after handing off to an existing process.
            # Reap only our own client, independent of observer lifetime.
            if not self.inline:
                threading.Thread(target=self._observer.wait, daemon=True).start()
        except FinThesisError:
            self.warning = "Native monitor unavailable. Verify the managed normalize Engine with ft engine status."
            return False
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            self.warning = "Could not open the native monitor. Check terminal availability."
            return False
        return True

    def close(self) -> None:
        if self.inline and self._observer:
            # Give an attached observer a chance to render final application status.
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._observer.wait(timeout=0.5)
            if self._observer.returncode not in (0, None):
                self.warning = "The native monitor stopped unexpectedly."
        if self.directory is not None:
            shutil.rmtree(self.directory, ignore_errors=True)
            self.directory = None
        if self.inline and self._observer:
            # Give the observer time to leave raw mode and restore the caller's TTY.
            try:
                self._observer.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(OSError):
                    self._observer.kill()
                self._observer.wait()

    async def watch(self, owner: asyncio.Task[object]) -> None:
        """A viewer may disappear without affecting work. Only inline can interrupt."""
        deadline = asyncio.get_running_loop().time() + 5
        while self.state == "running" and self.directory is not None:
            if self.browser:
                await asyncio.sleep(0.2)
                continue
            if not self.inline and asyncio.get_running_loop().time() >= deadline:
                if not (self.directory / "ready").is_file():
                    self.warning = "The desktop terminal did not attach. Follow application progress or reopen the monitor."
                return
            if self.inline and (self.directory / "cancel").is_file():
                owner.cancel()
                return
            if self._observer and self._observer.poll() not in (0, None):
                self.warning = (
                    "The native monitor stopped unexpectedly. The operation can continue."
                )
                return
            await asyncio.sleep(0.1)


async def _grace(session: Session) -> None:
    # Let the viewer read final registration status without delaying workflow results.
    await asyncio.sleep(0.5)
    while session.hold and session.directory is not None:
        await asyncio.sleep(10)
        if not session.attached():
            return


def _release(key: str, session: Session) -> None:
    with _lock:
        if _sessions.get(key) is session:
            del _sessions[key]
        session.close()


def reopen(key: str) -> bool:
    """Open another view only for a locally owned terminal session."""
    with _lock:
        session = _sessions.get(key)
        if not session or not key or (session.state != "running" and not session.hold):
            return False
    # Never hold the ownership lock while verifying or starting the executable.
    return session.launch()


def session_for(key: str) -> Session | None:
    with _lock:
        return _sessions.get(key)


def shutdown(keys: set[str] | None = None) -> None:
    """Remove retained status files. Observers exit without killing terminal applications."""
    with _lock:
        for key, session in list(_sessions.items()):
            if session.state != "running" and (keys is None or key in keys):
                session.close()
                del _sessions[key]


atexit.register(shutdown)


@contextlib.asynccontextmanager
async def observe(
    paths: ProjectPaths,
    operation: str,
    mode: Mode | None,
    *,
    terminal: str = "default",
    hold: bool = False,
    key: str = "",
) -> AsyncGenerator[Session | None]:
    """Observe preparation through final application outcome without changing receipts."""
    if mode is None:
        yield None
        return
    session = Session(paths, operation, mode == "inline", terminal, hold and mode == "terminal")
    session.browser = mode == "browser"
    token = _current.set(session)
    watcher = None
    started = False
    retained = key or str(id(session))
    try:
        started = await disk(session.launch)
        if started and not session.inline:
            with _lock:
                _sessions[retained] = session
        if started and (owner := asyncio.current_task()):
            watcher = asyncio.create_task(session.watch(owner))
        yield session
        session.finish(True)
    except (asyncio.CancelledError, KeyboardInterrupt):
        session.state = "cancelled"
        session.publish()
        raise
    except BaseException:
        session.finish(False)
        raise
    finally:
        _current.reset(token)
        if watcher:
            watcher.cancel()
        if session.inline:
            await disk(session.close)
        elif started and session.browser:

            async def _retain() -> None:
                await asyncio.sleep(5)
                _release(retained, session)

            session.cleanup = asyncio.create_task(_retain())
        elif started:
            session.cleanup = asyncio.create_task(_grace(session))
            session.cleanup.add_done_callback(lambda _: _release(retained, session))
        else:
            session.close()


def environment(argv: list[str], root: Path, directory: Path, *, execute: bool) -> dict[str, str]:
    """Bind the channel only to a pinned computation, never to checks or research tools."""
    env = child_environment()
    session = _current.get()
    if (
        not execute
        or session is None
        or session.state != "running"
        or session.directory is None
        or session.paths.root != root
        or len(argv) < 4
        or Path(argv[0]).parent != directory
    ):
        return env
    name = Path(argv[0]).name
    if name == "finthesis-normalize" and argv[1] == "--batch" and "--result-file" in argv:
        stage = "normalize"
    elif name == "finthesis-merge" and argv[1] == "--job" and "--result-file" in argv:
        stage = "merge"
    elif (
        name == "finthesis-convert"
        and argv[1] == "--job"
        and (
            argv[3:] == ["--run"]
            or len(argv) == 6
            and argv[3:5] == ["--run", "--registration-result"]
        )
    ):
        stage = "convert"
    else:
        return env
    try:
        (session.directory / "frame.json").unlink(missing_ok=True)
    except OSError:
        session.warning = "Could not reset the monitor for the next job."
        return env
    session.stage = stage
    session.publish()
    env[_KEY] = str(session.directory)
    return env
