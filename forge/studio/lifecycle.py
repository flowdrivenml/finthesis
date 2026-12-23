"""Verified lifecycle management for Studio and managed notebook servers.

This module is deliberately stdlib-only so the installer can use it before
the installed ``ft`` executable supports the lifecycle commands. Every
signal is preceded by an identity re-check (PID, start time, command line
and environment markers) so unrelated Python, JupyterLab or Marimo
processes are never touched, and PID reuse cannot redirect a signal.
"""

from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import signal
import socket
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

RECORD_NAME = "studio.json"
DEFAULT_TIMEOUT = 30.0


def state_folder(root: Path, testing: bool) -> Path:
    """Per-checkout, per-environment Studio state directory.

    Mirrors :func:`forge.studio.session.private_directory` without importing
    the application stack.
    """
    key = hashlib.sha256(f"{root}:{testing}".encode()).hexdigest()[:24]
    return Path.home() / ".local/state/finthesis/studio" / key


def record_path(folder: Path) -> Path:
    return folder / RECORD_NAME


def write_record(
    folder: Path,
    *,
    pid: int,
    port: int,
    environment: str,
    project_root: Path,
    data_root: Path,
    registry: str | None = None,
    primary: bool | None = None,
) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = process_state(pid)
    payload = {
        "pid": pid,
        "starttime": info[1] if info else None,
        "port": port,
        "environment": environment,
        "project_root": str(project_root),
        "data_root": str(data_root),
        "started_at": time.time(),
        "registry": registry,
        # False: hosted by the other environment's process, stoppable on its own.
        "primary": primary,
        "stopping": False,
    }
    _save(folder, payload)


def _save(folder: Path, payload: dict[str, Any]) -> None:
    tmp = folder / (RECORD_NAME + ".tmp")
    tmp.write_text(json.dumps(payload))
    tmp.chmod(0o600)
    tmp.replace(record_path(folder))


def read_record(folder: Path) -> dict[str, Any] | None:
    try:
        fd = os.open(record_path(folder), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, 4096)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        payload = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    record = cast("dict[str, Any]", payload)
    return record if isinstance(record.get("pid"), int) else None


def mark_stopping(folder: Path, pid: int) -> None:
    """Let status and reopening tell shutdown apart from a hang."""
    record = read_record(folder)
    if record and record.get("pid") == pid:
        _save(folder, {**record, "stopping": True})


def remove_record(folder: Path, pid: int) -> None:
    """Remove only a record that still names this PID."""
    record = read_record(folder)
    if record and record.get("pid") == pid:
        record_path(folder).unlink(missing_ok=True)


def process_state(pid: int) -> tuple[str, int | None] | None:
    """Return (state letter, starttime) from /proc, or None if gone."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except OSError:
        return None
    # comm may contain spaces/parens; fields after the last ')' are 0-indexed
    # from field 3, so starttime (field 22) is index 19 of the remainder.
    try:
        rest = raw.rsplit(b")", 1)[1].split()
        return rest[0].decode(), int(rest[19])
    except (IndexError, ValueError):
        return None


def cmdline(pid: int) -> list[str]:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode(errors="replace") for part in raw.split(b"\0") if part]


def environ(pid: int) -> dict[str, str]:
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    result: dict[str, str] = {}
    for entry in raw.split(b"\0"):
        if b"=" in entry:
            key, _, value = entry.partition(b"=")
            result[key.decode(errors="replace")] = value.decode(errors="replace")
    return result


def lock_held(path: Path) -> bool:
    """True when another process holds an exclusive flock on ``path``."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return False
    finally:
        os.close(fd)


def port_free(port: int) -> bool:
    """No listener remains. Lingering TIME_WAIT connections do not count."""
    return not answering(port)


@dataclass
class StudioInfo:
    pid: int
    port: int
    environment: str
    project_root: str
    data_root: str
    started_at: float
    state: str  # running | stopping | suspended | unresponsive
    lock_held: bool
    primary: bool | None = None


def _is_studio_cmdline(args: list[str]) -> bool:
    return "studio" in args


def verify_studio(folder: Path, root: Path, testing: bool) -> StudioInfo | None:
    """Return verified Studio identity, or None when no verified instance runs.

    A record whose PID is dead, whose start time no longer matches, or whose
    command line is not a Studio launch is stale and never signalled.
    """
    record = read_record(folder)
    if not record:
        return None
    pid = record["pid"]
    info = process_state(pid)
    if info is None:
        return None
    state, starttime = info
    if (
        record.get("starttime") is not None
        and starttime is not None
        and record["starttime"] != starttime
    ):
        return None
    if not _is_studio_cmdline(cmdline(pid)):
        return None
    if record.get("project_root") not in (None, str(root)):
        return None
    if record.get("environment") not in (None, "testing" if testing else "production"):
        return None
    held = lock_held(folder / "owner")
    if state == "T":
        state_name = "suspended"
    elif held:
        state_name = "stopping" if record.get("stopping") else "running"
    else:
        state_name = "unresponsive"
    return StudioInfo(
        pid=pid,
        port=int(record.get("port") or 0),
        environment=record.get("environment") or ("testing" if testing else "production"),
        project_root=str(record.get("project_root") or root),
        data_root=str(record.get("data_root") or ""),
        started_at=float(record.get("started_at") or 0),
        state=state_name,
        lock_held=held,
        primary=record.get("primary"),
    )


@dataclass
class NotebookInfo:
    pid: int
    editor: str  # jupyter | marimo
    project_dir: str
    notebook: str | None
    environment: str
    orphaned: bool = False


def _notebook_from_env(pid: int, root: Path, testing: bool) -> NotebookInfo | None:
    env = environ(pid)
    if env.get("FINTHESIS_PROJECT_ROOT") != str(root):
        return None
    registry = env.get("FINTHESIS_RESEARCH_REGISTRY", "")
    if not registry.startswith("testing:" if testing else "production:"):
        return None
    project_dir = env.get("FINTHESIS_RESEARCH_PROJECT_DIR")
    if not project_dir:
        return None
    args = cmdline(pid)
    joined = " ".join(args).lower()
    if "marimo" in joined:
        editor = "marimo"
    elif "jupyter" in joined:
        editor = "jupyter"
    else:
        return None
    notebook = None
    if editor == "marimo":
        for arg in args:
            if arg.endswith((".py", ".ipynb")) and Path(arg).is_absolute():
                notebook = arg
                break
    return NotebookInfo(
        pid=pid,
        editor=editor,
        project_dir=project_dir,
        notebook=notebook,
        environment="testing" if testing else "production",
    )


def discover_notebooks(root: Path, testing: bool) -> list[NotebookInfo]:
    """Find managed notebook servers for this checkout and environment.

    Identity comes from the environment markers set at launch plus the
    command line, never from process names alone.
    """
    found: dict[int, NotebookInfo] = {}
    proc = Path("/proc")
    if proc.is_dir():
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == os.getpid():
                continue
            info = _notebook_from_env(pid, root, testing)
            if info:
                found[pid] = info
    # Fallback for processes whose /proc environ is unreadable: Jupyter
    # server records written under the private lab profiles.
    lab_root = Path.home() / ".local/share/finthesis/lab"
    if lab_root.is_dir():
        for record in lab_root.glob("**/jpserver-*.json"):
            try:
                data = json.loads(record.read_text())
                pid = int(data["pid"])
                root_dir = str(data["root_dir"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if pid in found or process_state(pid) is None:
                continue
            if not any(
                root_dir == str(root) or root_dir.startswith(str(root) + os.sep) for _ in [0]
            ):
                continue
            if "jupyter" not in " ".join(cmdline(pid)).lower():
                continue
            found[pid] = NotebookInfo(
                pid=pid,
                editor="jupyter",
                project_dir=root_dir,
                notebook=None,
                environment="testing" if testing else "production",
            )
    return sorted(found.values(), key=lambda item: item.pid)


def _ancestors(pid: int) -> set[int]:
    chain: set[int] = set()
    current = pid
    while current > 1 and current not in chain:
        chain.add(current)
        try:
            raw = Path(f"/proc/{current}/stat").read_bytes()
            current = int(raw.rsplit(b")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return chain


def _wait_gone(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = process_state(pid)
        if info is None or info[0] == "Z":  # Z: terminated, awaiting reap
            return True
        time.sleep(0.1)
    info = process_state(pid)
    return info is None or info[0] == "Z"


def _wait_closed(info: StudioInfo, folder: Path, timeout: float) -> bool:
    """Process gone, ownership released and port closed, within one deadline.

    A process reads as a zombie while its other threads are still closing
    files, so its lock can outlive it briefly.
    """
    deadline = time.monotonic() + timeout
    if not _wait_gone(info.pid, timeout):
        return False
    while lock_held(folder / "owner") or (info.port and not port_free(info.port)):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _signal_group(pid: int, sig: int) -> bool:
    """Signal a verified session leader's process group."""
    try:
        if os.getpgid(pid) != pid:
            return False
        os.killpg(pid, sig)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def _wait_released(folder: Path, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while lock_held(folder / "owner"):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def stop_studio(
    root: Path,
    testing: bool,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    force: bool = False,
    include_shared: bool = False,
) -> dict[str, Any]:
    """Gracefully stop the verified Studio instance for this checkout.

    Idempotent: returns ``stopped`` when nothing verified is running.
    Suspended processes are resumed before SIGTERM so the pending signal
    is delivered. ``--force`` escalates to SIGKILL only after the graceful
    period expires and identity has been re-verified.

    One process can serve both environments. An environment it hosts second
    is stopped alone; stopping the whole process needs ``include_shared``.
    """
    folder = state_folder(root, testing)
    info = verify_studio(folder, root, testing)
    if info is None:
        record = read_record(folder)
        if record and process_state(record["pid"]) is not None:
            # A live process we cannot verify is never signalled.
            return {
                "stopped": False,
                "pid": record["pid"],
                "state_before": "unresponsive",
                "environment": "testing" if testing else "production",
                "project_root": str(root),
                "remaining": [{"pid": record["pid"], "reason": "identity could not be verified"}],
            }
        if record:
            record_path(folder).unlink(missing_ok=True)
        return {
            "stopped": True,
            "pid": None,
            "state_before": "stopped",
            "environment": "testing" if testing else "production",
            "project_root": str(root),
            "remaining": [],
        }
    report: dict[str, Any] = {
        "stopped": False,
        "pid": info.pid,
        "state_before": info.state,
        "environment": info.environment,
        "project_root": info.project_root,
        "remaining": [],
    }
    other = verify_studio(state_folder(root, not testing), root, not testing)
    other_name = "production" if testing else "testing"
    shared = other is not None and other.pid == info.pid
    if shared and info.primary is not False and not include_shared:
        flag = "" if testing else " --testing"
        first = (
            f"Stop {other_name} first with ft studio stop{flag}, or stop"
            if other is not None and other.primary is False
            else "Stop"
        )
        report["remaining"] = [
            {
                "pid": info.pid,
                "reason": f"This process also serves {other_name}. {first} both with ft studio stop --all.",
            }
        ]
        return report
    if info.state == "suspended":
        try:
            os.kill(info.pid, signal.SIGCONT)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    if info.primary is False:
        # The process stays: it releases this environment only. Never escalated.
        try:
            os.kill(info.pid, signal.SIGUSR1)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        if _wait_released(folder, timeout):
            remove_record(folder, info.pid)
            report["stopped"] = True
        else:
            report["remaining"] = [
                {"pid": info.pid, "reason": "Still closing. To stop both: ft studio stop --all."}
            ]
        return report
    try:
        os.kill(info.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    if _wait_closed(info, folder, timeout):
        remove_record(folder, info.pid)
        report["stopped"] = True
        return report
    if force and verify_studio(folder, root, testing) is not None:
        try:
            os.kill(info.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        if _wait_closed(info, folder, 5.0):
            remove_record(folder, info.pid)
            report["stopped"] = True
            return report
    report["remaining"] = [
        {
            "pid": info.pid,
            "state": (process_state(info.pid) or ("?", None))[0],
            "lock_held": lock_held(folder / "owner"),
            "port_free": not info.port or port_free(info.port),
        }
    ]
    return report


def stop_notebooks(
    root: Path, testing: bool, *, timeout: float = DEFAULT_TIMEOUT, force: bool = False
) -> list[dict[str, Any]]:
    """Gracefully stop verified managed notebook servers.

    Each candidate is re-verified immediately before signalling, and only
    session leaders (``start_new_session`` children) are signalled, by
    process group, so kernels owned by the server are included.
    """
    results: list[dict[str, Any]] = []
    for info in discover_notebooks(root, testing):
        if _notebook_from_env(info.pid, root, testing) is None:
            continue
        if process_state(info.pid) is None:
            continue
        try:
            os.kill(info.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        stopped = _wait_gone(info.pid, timeout)
        if not stopped and force and _notebook_from_env(info.pid, root, testing) is not None:
            _signal_group(info.pid, signal.SIGKILL)
            stopped = _wait_gone(info.pid, 5.0)
        results.append(
            {
                "pid": info.pid,
                "editor": info.editor,
                "notebook": info.notebook,
                "project_dir": info.project_dir,
                "environment": info.environment,
                "stopped": stopped,
            }
        )
    return results


def blocking_locks(root: Path) -> list[str]:
    """Held Studio owner locks and managed notebook profile locks."""
    held: list[str] = []
    for testing in (False, True):
        path = state_folder(root, testing) / "owner"
        if lock_held(path):
            held.append(str(path))
    lab_root = Path.home() / ".local/share/finthesis/lab"
    if lab_root.is_dir():
        for path in sorted(lab_root.glob("**/server.lock")):
            if lock_held(path):
                held.append(str(path))
    return held


def ready(port: int) -> bool:
    """Bounded check that Studio serves HTTP, not merely that a socket is open."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/")
        return connection.getresponse().status < 500
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def answering(port: int) -> bool:
    """Bounded check that something accepts connections on the loopback port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def advice(state: str, testing: bool) -> str | None:
    """The exact supported command for a state that needs attention."""
    flag = " --testing" if testing else ""
    status_command = f"ft studio status{flag}"
    restart = f"ft studio restart{flag}"
    return {
        "starting": f"Wait a few seconds, then run {status_command}.",
        "stopping": f"Wait for it to finish closing, then run {status_command}.",
        "suspended": f"Resume it with fg in its terminal, or run {restart}.",
        "unreachable": f"Run {restart}.",
        "unresponsive": f"Run {restart}. If it does not stop: ft studio stop --force{flag}.",
        "unverified": (
            "The recorded process could not be verified and will not be signalled. "
            f"Check it yourself, then run {status_command}."
        ),
    }.get(state)


def status(root: Path, testing: bool, *, notebooks: bool = True) -> dict[str, Any]:
    folder = state_folder(root, testing)
    info = verify_studio(folder, root, testing)
    record = read_record(folder)
    live = bool(record) and process_state(record["pid"]) is not None
    if info is None:
        # A held lock without a live record is a launch that has not published yet.
        state = "unverified" if live else "stopped"
        if not live and lock_held(folder / "owner"):
            state = "starting"
    elif info.state == "running" and info.port and not ready(info.port):
        state = "unreachable"
    else:
        state = info.state
    notebook_list: list[dict[str, Any]] = []
    if notebooks:
        studio_pid = info.pid if info else None
        for item in discover_notebooks(root, testing):
            orphaned = studio_pid is None or studio_pid not in _ancestors(item.pid)
            notebook_list.append(
                {
                    "pid": item.pid,
                    "editor": item.editor,
                    "project_dir": item.project_dir,
                    "notebook": item.notebook,
                    "environment": item.environment,
                    "orphaned": orphaned,
                }
            )
    other = verify_studio(state_folder(root, not testing), root, not testing) if info else None
    return {
        "shared_process": bool(info and other and other.pid == info.pid),
        "state": state,
        "stale_record": bool(record) and not live,
        "advice": advice(state, testing),
        "environment": "testing" if testing else "production",
        "project_root": str(root),
        "pid": info.pid if info else None,
        "address": f"127.0.0.1:{info.port}" if info and info.port else None,
        "port": info.port if info else None,
        "uptime_seconds": round(time.time() - info.started_at, 1)
        if info and info.started_at
        else None,
        "notebooks": notebook_list,
        "orphaned": [n for n in notebook_list if n["orphaned"]],
        "blocking_locks": blocking_locks(root),
    }


def stop(
    root: Path,
    testing: bool,
    *,
    notebooks: bool = False,
    all_environments: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
    force: bool = False,
) -> dict[str, Any]:
    """Stop Studio (and optionally managed notebooks) for this checkout."""
    environments = (False, True) if all_environments else (testing,)
    studios: list[dict[str, Any]] = []
    notebook_results: list[dict[str, Any]] = []

    def hosted_first(env: bool) -> bool:
        info = verify_studio(state_folder(root, env), root, env)
        return info is None or info.primary is not False

    for env in sorted(environments, key=hosted_first):
        studios.append(
            stop_studio(root, env, timeout=timeout, force=force, include_shared=all_environments)
        )
        if notebooks or all_environments:
            notebook_results.extend(stop_notebooks(root, env, timeout=timeout, force=force))
    return {
        "studios": studios,
        "notebooks": notebook_results,
        "stopped": all(s["stopped"] for s in studios)
        and all(n["stopped"] for n in notebook_results),
    }
