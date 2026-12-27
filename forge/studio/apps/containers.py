"""Apps that run as containers: built, started, updated and removed with Docker.

Every command is an argument list built here from the reviewed list. The browser
chooses an app and an action, never an image, path, port or argument. Only the
Compose project "finthesis-<app>" and images labelled by this module are touched.
"""

import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from forge.shared.errors import FinThesisError
from forge.studio.apps import catalogue, jobs, launch

COMPOSE = Path(__file__).with_name("compose")
PORTS = range(8480, 8580)
# A from-source build needs room for toolchains as well as the result.
FREE_BYTES = 12 * 1024**3
READY_SECONDS = 180.0
CHECK_EVERY = 6 * 3600
TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
COMMIT = re.compile(r"[0-9a-f]{40}")
ARCHITECTURES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
INSTALL_DOCS = "https://docs.docker.com/engine/install/"
ACCESS_DOCS = "https://docs.docker.com/engine/install/linux-postinstall/"
COMPOSE_DOCS = "https://docs.docker.com/compose/install/linux/"

type ContainerState = Literal["absent", "stopped", "running", "busy", "failed"]


class Release(BaseModel):
    version: str
    commit: str


class _Published(BaseModel):
    tag_name: str
    draft: bool = False
    prerelease: bool = False


class _Target(BaseModel):
    sha: str
    type: str


class _Ref(BaseModel):
    object: _Target


class Offer(BaseModel):
    version: str
    # Whether this is the version FinThesis pinned.
    reviewed: bool


class Saved(BaseModel):
    port: int
    installed: bool = False
    version: str
    commit: str
    failed: str = ""
    stop_with_studio: bool = False
    notice_seen: bool = False
    latest: Release | None = None
    checked_at: float = 0
    # Set while an update is switching, so an interrupted one can be undone.
    previous: Release | None = None
    backup: str = ""
    updating: bool = False


class ContainerStatus(BaseModel):
    state: ContainerState
    installed: bool
    version: str
    port: int | None
    url: str
    # Data left by a removed app.
    data_kept: bool
    update: Offer | None
    stop_with_studio: bool
    notice_seen: bool
    message: str


class Problem(Exception):
    def __init__(self, reason: str, help: str) -> None:
        super().__init__(reason)
        self.help = help


def data_home() -> Path:
    base = os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "finthesis/apps"


def environment() -> dict[str, str]:
    """A shell value would override the private file, so none may get through."""
    env = launch.clean_environment()
    for key in list(env):
        if key.startswith(("APP_", "COMPOSE_")) or key == "DOCKER_DEFAULT_PLATFORM":
            del env[key]
    env["BUILDKIT_PROGRESS"] = "plain"
    return env


def _ask(command: list[str], timeout: float = 20) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=environment(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return 1, "", "timed out"
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def docker(spec: catalogue.Container) -> str:
    """The Docker program, after checking that it can run this app here."""
    program = shutil.which("docker")
    if not program:
        raise Problem("Docker is not installed.", INSTALL_DOCS)
    remote = os.getenv("DOCKER_HOST", "")
    if not remote:
        remote = _ask([program, "context", "inspect", "-f", "{{.Endpoints.docker.Host}}"])[1]
    if remote and not remote.startswith("unix://"):
        raise Problem(
            "Docker is set to another computer. Studio only installs on this one.", INSTALL_DOCS
        )
    code, server, error = _ask([program, "version", "--format", "{{.Server.Arch}}"])
    if code:
        if "permission denied" in error.lower():
            raise Problem("Your account is not permitted to use Docker.", ACCESS_DOCS)
        raise Problem("Docker is installed but not running.", INSTALL_DOCS)
    code, compose, _ = _ask([program, "compose", "version", "--short"])
    if code or compose.lstrip("v").startswith("1."):
        raise Problem("Docker Compose version 2 is missing.", COMPOSE_DOCS)
    machine = platform.machine()
    for name in (ARCHITECTURES.get(machine.lower(), machine), server):
        if name not in spec.platforms:
            raise Problem(
                f"This app cannot be built for {name} processors, only "
                + ", ".join(spec.platforms)
                + ".",
                spec.source,
            )
    return program


def healthy(port: int, path: str) -> bool:
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}{path}", timeout=2, trust_env=False, follow_redirects=False
        )
        body = response.json()
        return response.status_code == 200 and body.get("ok") is True and body.get("local") is True
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def port_free(port: int) -> bool:
    # "localhost" may mean either address, so neither may belong to someone else.
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind((address, port))
        except OSError as error:
            if family == socket.AF_INET or error.errno == 98:
                return False
    return True


def _newer(version: str, than: str) -> bool:
    new, old = TAG.fullmatch(version), TAG.fullmatch(than)
    if not new or not old:
        return False
    return tuple(map(int, new.groups())) > tuple(map(int, old.groups()))


def latest_release(repository: str) -> Release | None:
    """The newest published release and the exact commit its tag names."""

    def get(path: str) -> bytes:
        response = httpx.get(
            f"https://api.github.com/repos/{repository}/{path}",
            timeout=10,
            follow_redirects=False,
            headers={"Accept": "application/vnd.github+json"},
        )
        response.raise_for_status()
        return response.content

    try:
        release = _Published.model_validate_json(get("releases/latest"))
        tag = release.tag_name
        if not TAG.fullmatch(tag) or release.draft or release.prerelease:
            return None
        target = _Ref.model_validate_json(get(f"git/ref/tags/{tag}")).object
        if target.type == "tag":
            target = _Ref.model_validate_json(get(f"git/tags/{target.sha}")).object
        if target.type != "commit" or not COMMIT.fullmatch(target.sha):
            return None
        return Release(version=tag, commit=target.sha)
    except (httpx.HTTPError, ValueError):
        return None


class App:
    """One container app. Its settings, passwords and backups live in `folder`."""

    def __init__(self, tool: catalogue.Tool) -> None:
        assert tool.install.container
        self.tool = tool
        self.spec = tool.install.container
        self.name = "finthesis-" + tool.id
        self.folder = data_home() / tool.id
        self.lock = threading.RLock()

    # Saved state and secrets

    def saved(self) -> Saved | None:
        try:
            path = self.folder / "state.json"
            if path.is_symlink():
                return None
            return Saved.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            return None

    def _private(self, name: str, content: str) -> None:
        for folder in (self.folder.parent, self.folder, self.folder / "backups"):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder.chmod(0o700)
        pending = self.folder / (name + ".new")
        pending.unlink(missing_ok=True)
        handle = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(content)
        pending.replace(self.folder / name)

    def save(self, state: Saved) -> None:
        with self.lock:
            self._private("state.json", state.model_dump_json())

    def change(self, **values: object) -> None:
        with self.lock:
            state = self.saved()
            if state:
                self.save(state.model_copy(update=values))

    def secrets(self) -> dict[str, str]:
        try:
            text = (self.folder / "env").read_text(encoding="utf-8")
        except OSError:
            return {}
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)

    def image(self, commit: str) -> str:
        return f"{self.name}:{commit[:12]}"

    def configure(self, state: Saved, commit: str) -> None:
        """Passwords are made once: the database keeps the first one it saw."""
        old = self.secrets()
        values = {
            "APP_IMAGE": self.image(commit),
            "APP_PORT": str(state.port),
            "APP_DB_PASSWORD": old.get("APP_DB_PASSWORD") or secrets.token_urlsafe(24),
            "APP_LOGIN_PASSWORD": old.get("APP_LOGIN_PASSWORD") or secrets.token_urlsafe(18),
        }
        self._private("env", "".join(f"{key}={value}\n" for key, value in values.items()))

    def choose_port(self) -> int:
        state = self.saved()
        if state:
            return state.port
        port = next((port for port in PORTS if port_free(port)), None)
        if port is None:
            raise FinThesisError("No free local port was found.")
        return port

    def redacted(self, write: Callable[[str], None]) -> Callable[[str], None]:
        def clean(line: str) -> None:
            for key, value in self.secrets().items():
                if key.endswith("PASSWORD") and value:
                    line = line.replace(value, "•••")
            write(line)

        return clean

    # Commands

    def compose(self, program: str, *arguments: str) -> list[str]:
        return [
            program,
            "compose",
            "--project-name",
            self.name,
            "--project-directory",
            str(self.folder),
            "--env-file",
            str(self.folder / "env"),
            "--file",
            str(COMPOSE / self.spec.compose),
            *arguments,
        ]

    def build_command(self, program: str, release: Release) -> list[str]:
        return [
            program,
            "build",
            "--tag",
            self.image(release.commit),
            "--label",
            "finthesis.app=" + self.tool.id,
            f"{self.spec.source}.git#{release.commit}",
        ]

    def _run(
        self,
        command: list[str],
        write: Callable[[str], None],
        cancel: threading.Event,
        *,
        source: Path | None = None,
        target: Path | None = None,
    ) -> None:
        jobs.execute(command, environment(), write, cancel, source=source, target=target)

    def running(self) -> bool:
        program = shutil.which("docker")
        if not program:
            return False
        code, found, _ = _ask(
            [program, "ps", "-q", "--filter", "label=com.docker.compose.project=" + self.name]
        )
        return not code and bool(found)

    def ready(self, state: Saved) -> bool:
        return healthy(state.port, self.spec.health) and self.running()

    # Tasks run by the one job runner

    def _wait(
        self,
        program: str,
        state: Saved,
        write: Callable[[str], None],
        cancel: threading.Event,
    ) -> None:
        write("Waiting for the app to answer…")
        deadline = time.monotonic() + READY_SECONDS
        while not healthy(state.port, self.spec.health):
            if cancel.wait(0.5):
                raise FinThesisError("Cancelled.")
            if time.monotonic() > deadline:
                _, output, error = _ask(self.compose(program, "logs", "--no-color", "--tail", "60"))
                for line in (output or error).splitlines():
                    write(line)
                raise jobs.Explained(
                    f"{self.tool.name} started but did not become ready. The log shows why."
                )

    def _port_check(self, state: Saved) -> None:
        if not self.running() and not port_free(state.port):
            raise jobs.Explained(
                f"Port {state.port} is in use by another program. Stop that program and try "
                "again. Studio keeps this port, because your browser ties layouts and keys to it."
            )

    def _build(
        self,
        program: str,
        release: Release,
        write: Callable[[str], None],
        cancel: threading.Event,
    ) -> None:
        if not _ask([program, "image", "inspect", self.image(release.commit)])[0]:
            return
        root = _ask([program, "info", "--format", "{{.DockerRootDir}}"])[1]
        with suppress(OSError):
            if root and shutil.disk_usage(root).free < FREE_BYTES:
                raise jobs.Explained(
                    f"There is not enough free disk space. The build needs about "
                    f"{FREE_BYTES // 1024**3} GB free in {root}."
                )
        write(f"Building {release.version}. The first build can take a long time.")
        self._run(self.build_command(program, release), write, cancel)

    def _up(
        self,
        program: str,
        state: Saved,
        write: Callable[[str], None],
        cancel: threading.Event,
    ) -> None:
        up = ("up", "--detach", "--remove-orphans")
        # The server prepares the database alone. Started together on a new one,
        # it and the recorder run the same migrations and the server stops.
        self._run(self.compose(program, *up, "server"), write, cancel)
        self._wait(program, state, write, cancel)
        self._run(self.compose(program, *up), write, cancel)

    def _halt(self, program: str, *services: str) -> None:
        _ask(self.compose(program, "stop", *services), timeout=120)

    def install_task(self, port: int) -> jobs.Task:
        def task(write: Callable[[str], None], cancel: threading.Event) -> None:
            write = self.redacted(write)
            program = self._program()
            state = self.saved() or Saved(
                port=port, version=self.spec.version, commit=self.spec.commit
            )
            # A removed app comes back at the version its database was left at.
            release = Release(version=state.version, commit=state.commit)
            if _newer(self.spec.version, state.version):
                release = Release(version=self.spec.version, commit=self.spec.commit)
            volume = self.name + "_pgdata"
            if not self.secrets() and not _ask([program, "volume", "inspect", volume])[0]:
                raise jobs.Explained(
                    f"Docker already has the data volume {volume}, but its password file is "
                    "missing. Restore that file or remove the volume yourself."
                )
            self.configure(state, release.commit)
            self.save(state.model_copy(update={"failed": ""}))
            try:
                self._port_check(state)
                self._build(program, release, write, cancel)
                self._up(program, state, write, cancel)
            except Exception as error:
                self._halt(program)
                self.change(failed="" if cancel.is_set() else str(error))
                raise
            self.change(installed=True, version=release.version, commit=release.commit, failed="")

        return task

    def _program(self) -> str:
        try:
            return docker(self.spec)
        except Problem as problem:
            raise jobs.Explained(f"{problem} See {problem.help}") from None

    def start_task(self) -> jobs.Task:
        def task(write: Callable[[str], None], cancel: threading.Event) -> None:
            write = self.redacted(write)
            program = self._program()
            state = self.saved()
            assert state and state.installed
            try:
                if state.updating:
                    self._roll_back(program, state, write)
                    state = self.saved()
                    assert state
                self._port_check(state)
                self._up(program, state, write, cancel)
            except Exception as error:
                if not cancel.is_set():
                    self.change(failed=str(error))
                else:
                    self._halt(program)
                raise
            self.change(failed="")

        return task

    def _database(self, program: str, *command: str) -> list[str]:
        return self.compose(program, "exec", "-T", "postgres", *command)

    def _roll_back(self, program: str, state: Saved, write: Callable[[str], None]) -> None:
        """Back to the version and database from just before the update."""
        previous, backup = state.previous, Path(state.backup)
        assert previous and backup.is_file()
        write(f"Returning to {previous.version} and restoring the database…")
        # Cancelling the update must not cancel undoing it.
        steady = threading.Event()
        self._halt(program, "server", "recorder")
        self.configure(state, previous.commit)
        self._run(self.compose(program, "up", "--detach", "--wait", "postgres"), write, steady)
        self._run(self._database(program, "dropdb", "-U", "app", "--force", "app"), write, steady)
        self._run(self._database(program, "createdb", "-U", "app", "app"), write, steady)
        self._run(
            self._database(
                program, "psql", "-U", "app", "-d", "app", "-q", "-v", "ON_ERROR_STOP=1"
            ),
            write,
            steady,
            source=backup,
        )
        self.change(updating=False, version=previous.version, commit=previous.commit)

    def update_task(self, release: Release) -> jobs.Task:
        def task(write: Callable[[str], None], cancel: threading.Event) -> None:
            write = self.redacted(write)
            program = self._program()
            state = self.saved()
            assert state and state.installed
            if state.updating:
                self._roll_back(program, state, write)
                state = self.saved()
                assert state
            old = Release(version=state.version, commit=state.commit)
            # The old version keeps running while the new one is built.
            self._build(program, release, write, cancel)
            self._run(self.compose(program, "up", "--detach", "--wait", "postgres"), write, cancel)
            self._halt(program, "server", "recorder")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = self.folder / "backups" / f"{old.version}-{stamp}.sql"
            try:
                write("Backing up the database…")
                self._run(
                    self._database(program, "pg_dump", "-U", "app", "-d", "app"),
                    write,
                    cancel,
                    target=backup,
                )
                if not backup.stat().st_size:
                    raise jobs.Explained("The backup was empty, so nothing was changed.")
            except Exception:
                backup.unlink(missing_ok=True)
                _ask(self.compose(program, "up", "--detach"), timeout=120)
                raise
            state = state.model_copy(
                update={"previous": old, "backup": str(backup), "updating": True}
            )
            self.save(state)
            try:
                self.configure(state, release.commit)
                self._up(program, state, write, cancel)
            except Exception:
                try:
                    self._roll_back(program, state, write)
                    self._up(program, state, write, threading.Event())
                except Exception:
                    raise jobs.Explained(
                        f"The update failed and {old.version} could not be restored yet. "
                        f"Press Retry. The database backup is {backup}."
                    ) from None
                if cancel.is_set():
                    raise
                raise jobs.Explained(
                    f"The update failed, so {self.tool.name} is back on {old.version}. "
                    f"The database backup is {backup}."
                ) from None
            self.change(updating=False, version=release.version, commit=release.commit, failed="")
            self._drop_images(program, keep={release.commit, old.commit})

        return task

    def _drop_images(self, program: str, keep: set[str]) -> None:
        kept = {self.image(commit) for commit in keep}
        _, listed, _ = _ask(
            [
                program,
                "image",
                "ls",
                "--filter",
                "label=finthesis.app=" + self.tool.id,
                "--format",
                "{{.Repository}}:{{.Tag}}",
            ]
        )
        for image in listed.split():
            if image.startswith(self.name + ":") and image not in kept:
                _ask([program, "image", "rm", image], timeout=60)

    # Direct actions

    def offer(self, state: Saved) -> Offer | None:
        best = Release(version=self.spec.version, commit=self.spec.commit)
        if state.latest and _newer(state.latest.version, best.version):
            best = state.latest
        if not state.installed or not _newer(best.version, state.version):
            return None
        return Offer(version=best.version, reviewed=best.commit == self.spec.commit)

    def release_for(self, version: str) -> Release:
        """Only the version Studio itself offered; the browser just confirms it."""
        state = self.saved()
        offer = state and self.offer(state)
        if not state or not offer or offer.version != version:
            raise FinThesisError("That update is not on offer. Check again.")
        if offer.reviewed:
            return Release(version=self.spec.version, commit=self.spec.commit)
        assert state.latest
        return state.latest

    def check_updates(self, *, force: bool = False) -> None:
        state = self.saved()
        if not state or not state.installed:
            return
        if not force and time.time() - state.checked_at < CHECK_EVERY:
            return
        found = latest_release(self.spec.repository)
        if force and not found:
            raise FinThesisError("Could not ask GitHub for the newest release. Try again later.")
        self.change(checked_at=time.time(), **({"latest": found} if found else {}))

    def status(self, *, busy: bool = False) -> ContainerStatus:
        state = self.saved()
        if not state:
            kind: ContainerState = "busy" if busy else "absent"
        elif busy:
            kind = "busy"
        elif state.installed and self.ready(state):
            kind = "running"
        elif state.failed:
            kind = "failed"
        else:
            kind = "stopped" if state.installed else "absent"
        return ContainerStatus(
            state=kind,
            installed=bool(state and state.installed),
            version=state.version if state else self.spec.version,
            port=state.port if state else None,
            # Not 127.0.0.1: browsers would send Studio's own cookie to any port there.
            url=f"http://localhost:{state.port}/" if state and state.installed else "",
            data_kept=bool(state and not state.installed and self.secrets()),
            update=self.offer(state) if state else None,
            stop_with_studio=bool(state and state.stop_with_studio),
            notice_seen=bool(state and state.notice_seen),
            message=state.failed if state else "",
        )

    def stop(self) -> None:
        program = self._checked()
        code, _, _ = _ask(self.compose(program, "stop"), timeout=120)
        if code:
            raise FinThesisError(f"Docker could not stop {self.tool.name}.")
        self.change(failed="")

    def _checked(self) -> str:
        if not self.saved() or not self.secrets():
            raise FinThesisError(f"{self.tool.name} is not installed.")
        try:
            return docker(self.spec)
        except Problem as problem:
            raise FinThesisError(f"{problem} See {problem.help}") from None

    def log(self) -> list[str]:
        program = self._checked()
        _, output, error = _ask(self.compose(program, "logs", "--no-color", "--tail", "200"), 60)
        lines: list[str] = []
        clean = self.redacted(lines.append)
        for line in (output or error).splitlines():
            clean(line[:500])
        return lines

    def password(self) -> str:
        value = self.secrets().get("APP_LOGIN_PASSWORD")
        if not value:
            raise FinThesisError(f"{self.tool.name} is not installed.")
        return value

    def remove(self, *, delete_data: bool) -> None:
        program = self._checked()
        down = ["down", "--remove-orphans", *(["--volumes"] if delete_data else [])]
        code, _, _ = _ask(self.compose(program, *down), timeout=180)
        if code:
            raise FinThesisError(f"Docker could not remove {self.tool.name}. Nothing was deleted.")
        self._drop_images(program, keep=set())
        if delete_data:
            shutil.rmtree(self.folder)
        else:
            self.change(installed=False, failed="", updating=False)

    def shutdown(self) -> None:
        state = self.saved()
        if state and state.installed and state.stop_with_studio:
            with suppress(FinThesisError):
                self.stop()


class Settings(BaseModel):
    stop_with_studio: bool = Field(strict=True)
