"""Run one install at a time, keep its output and allow cancelling it."""

import os
import signal
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from forge.shared.errors import FinThesisError
from forge.shared.presentation.runs import safe_text

LINES = 200
GRACE = 5

type State = Literal["running", "done", "failed", "cancelled"]


class InstallJob(BaseModel):
    id: str
    tool: str
    name: str
    command: str
    state: State
    message: str
    log: list[str]


def explain(log: str) -> str:
    """A plain reason for the common failures."""
    text = log.lower()
    for words, reason in (
        (("no space left",), "There is not enough free disk space."),
        (
            (
                "could not resolve",
                "network is unreachable",
                "failed to connect",
                "dns error",
                "timed out",
                "connection refused",
                "failed to fetch",
            ),
            "The download failed. Check your internet connection.",
        ),
        (("permission denied",), "Permission was denied."),
        (
            ("nothing matches", "not found in", "no solution found", "no versions of"),
            "That package is not available for this computer.",
        ),
    ):
        if any(word in text for word in words):
            return reason
    return "The install did not finish. The log shows what the installer said."


# A task reports its output and stops when the event is set.
type Task = Callable[[Callable[[str], None], threading.Event], None]


def command_task(command: list[str], environment: dict[str, str]) -> Task:
    """Run a program as an argument list in its own process group."""

    def run(write: Callable[[str], None], cancel: threading.Event) -> None:
        try:
            child = subprocess.Popen(
                command,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                start_new_session=True,
            )
        except OSError:
            raise FinThesisError("The installer could not be started.") from None

        def stop() -> None:
            while not cancel.wait(0.1):
                if child.poll() is not None:
                    return
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=GRACE)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)

        watcher = threading.Thread(target=stop, daemon=True)
        watcher.start()
        assert child.stdout
        with child.stdout:
            for line in child.stdout:
                write(line)
        code = child.wait()
        watcher.join()
        if code:
            raise FinThesisError(f"The installer stopped with code {code}.")

    return run


class Jobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._job: InstallJob | None = None
        self._log: deque[str] = deque(maxlen=LINES)
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    def current(self) -> InstallJob | None:
        with self._lock:
            return self._job and self._job.model_copy(update={"log": list(self._log)})

    def start(
        self,
        tool: str,
        name: str,
        command: str,
        task: Task,
        check: Callable[[], bool],
    ) -> InstallJob:
        with self._lock:
            if self._job and self._job.state == "running":
                raise FinThesisError(
                    f"{self._job.name} is being installed. Wait for it or cancel it."
                )
            self._cancel = threading.Event()
            self._log = deque(maxlen=LINES)
            self._job = InstallJob(
                id=str(uuid4()),
                tool=tool,
                name=name,
                command=command,
                state="running",
                message="Installing…",
                log=[],
            )
            self._thread = threading.Thread(
                target=self._run, args=(task, check, self._cancel), daemon=True
            )
            self._thread.start()
        job = self.current()
        assert job
        return job

    def _write(self, line: str) -> None:
        with self._lock:
            self._log.append(safe_text(line.rstrip())[:500])

    def _finish(self, state: State, message: str) -> None:
        with self._lock:
            assert self._job
            self._job.state = state
            self._job.message = message

    def _run(self, task: Task, check: Callable[[], bool], cancel: threading.Event) -> None:
        stopped = "Cancelled. Some downloaded files may remain."
        try:
            task(self._write, cancel)
            if cancel.is_set():
                self._finish("cancelled", stopped)
            elif check():
                self._finish("done", "Installed.")
            else:
                self._finish(
                    "failed", "The installer finished, but Studio cannot find the app afterwards."
                )
        except Exception as error:
            if cancel.is_set():
                self._finish("cancelled", stopped)
                return
            self._write(str(error))
            with self._lock:
                log = "\n".join(self._log)
            self._finish("failed", explain(log))

    def cancel(self) -> None:
        with self._lock:
            if not self._job or self._job.state != "running":
                raise FinThesisError("Nothing is being installed.")
            self._cancel.set()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def shutdown(self) -> None:
        with self._lock:
            self._cancel.set()
        self.wait(GRACE * 2)
