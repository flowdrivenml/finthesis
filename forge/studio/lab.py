"""One supervised loopback JupyterLab per project and pinned Studio context."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict

from forge.lab import projects
from forge.shared.database.connection import database_environment, selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.startup.context import ApplicationContext
from forge.studio.lab_profile import diagnostics as diagnostics
from forge.studio.lab_profile import ensure_private, environment, profile

if TYPE_CHECKING:
    from fastapi import APIRouter


class Open(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebook: str | None = None


class Stop(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: Literal[True]


class Status(BaseModel):
    state: Literal["stopped", "starting", "ready", "failed", "stopping"]
    project_id: str
    message: str
    url: str | None = None
    instance: str | None = None


@dataclass
class Process:
    child: subprocess.Popen[bytes]
    runtime: Path
    instance: str
    project: projects.Project
    registry: str
    base: str = ""

    @property
    def redirect(self) -> Path:
        raise NotImplementedError

    def ready(self) -> bool:
        raise NotImplementedError

    def stop(self) -> None:
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait(timeout=5)
        shutil.rmtree(self.runtime, ignore_errors=True)


class LabProcess(Process):
    @property
    def redirect(self) -> Path:
        return self.runtime / f"jpserver-{self.child.pid}-open.html"

    def ready(self) -> bool:
        if self.child.poll() is not None or not self.redirect.is_file():
            return False
        with suppress(ValueError, OSError, KeyError, httpx.HTTPError):
            record = json.loads((self.runtime / f"jpserver-{self.child.pid}.json").read_bytes())
            base = f"http://127.0.0.1:{record['port']}/ft-{self.instance}/"
            if (
                record["pid"] != self.child.pid
                or record["url"] != base
                or not record["token"]
                or record["root_dir"] != str(self.project.directory)
            ):
                return False
            # The random base belongs to our child. Never forward a token to a port.
            with httpx.Client(timeout=1, trust_env=False) as client:
                if client.get(base + "login").status_code == 200 and self.child.poll() is None:
                    self.base = base
                    return True
        return False


def destination(project: projects.Project, notebook: str | None) -> str:
    path = "lab/workspaces/ft-" + project.id
    if notebook is not None:
        name = notebook.removeprefix("notebooks/")
        if notebook != "notebooks/" + name or name not in projects.notebooks(project):
            raise FinThesisError("Select an existing, regular project notebook.")
        path += "/tree/notebooks/" + quote(name, safe="")
    return path


class Server:
    label = "JupyterLab"

    def __init__(self, project_id: str) -> None:
        self.lock = threading.Lock()
        self.process: Process | None = None
        self.status = Status(
            state="stopped", project_id=project_id, message=f"{self.label} is stopped."
        )

    def inspect(self) -> Status:
        if self.lock.acquire(blocking=False):
            try:
                if self.process and self.process.child.poll() is not None:
                    self.process.stop()
                    self.process = None
                    self.status = Status(
                        state="failed",
                        project_id=self.status.project_id,
                        message=f"{self.label} exited. Retry to start a new session.",
                    )
            finally:
                self.lock.release()
        return self.status

    def prepare(
        self, context: ApplicationContext, notebook: str | None
    ) -> tuple[projects.Project, list[str], str]:
        project, argv = projects.lab_command(context.paths, self.status.project_id)
        return project, argv, destination(project, notebook)

    def launch(
        self,
        context: ApplicationContext,
        project: projects.Project,
        registry: str,
        argv: list[str],
        route: str,
        instance: str,
        runtime: Path,
        lock: int,
    ) -> Process:
        argv.extend(
            [
                "--no-browser",
                "--ServerApp.port=0",
                "--ServerApp.port_retries=0",
                "--ServerApp.base_url=/ft-" + instance + "/",
                "--LabApp.default_url=/" + route,
                "--ServerApp.allow_remote_access=False",
                "--LabApp.extension_manager=readonly",
            ]
        )
        child = subprocess.Popen(
            argv,
            cwd=project.directory,
            env=environment(context, project, registry, runtime),
            pass_fds=(lock,),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return LabProcess(child, runtime, instance, project, registry)

    def directory(
        self, context: ApplicationContext, project: projects.Project, registry: str
    ) -> Path:
        return profile(context, project, registry)

    def open(
        self, context: ApplicationContext, registry: str, notebook: str | None, browser: bool
    ) -> Status:
        with self.lock:
            identity = self.status.project_id
            if self.process and self.process.child.poll() is not None:
                self.process.stop()
                self.process = None
            if self.process:
                project, _, route = self.prepare(context, notebook)
                active = self.process
                if active.registry != registry or active.project != project or not active.ready():
                    raise FinThesisError(
                        f"{self.label} ownership or readiness changed. Stop {self.label} before retrying."
                    )
                self.status = Status(
                    state="ready",
                    project_id=identity,
                    url=active.base + route,
                    instance=active.instance,
                    message=f"{self.label} is already running. Return to the editing tab or open the link if it was closed.",
                )
                return self.status
            self.status = Status(
                state="starting", project_id=identity, message=f"Starting {self.label}."
            )
            try:
                project, argv, route = self.prepare(context, notebook)
                base = self.directory(context, project, registry)
                ensure_private(base)
                with acquire_file_lock(base / "server.lock") as lock:
                    runtime = Path(tempfile.mkdtemp(prefix="runtime-", dir=base))
                    instance = uuid4().hex
                    try:
                        active = self.launch(
                            context,
                            project,
                            registry,
                            argv,
                            route,
                            instance,
                            runtime,
                            lock.fileno(),
                        )
                    except BaseException:
                        shutil.rmtree(runtime, ignore_errors=True)
                        raise
                    self.process = active
                    deadline = time.monotonic() + 35
                    while not active.ready():
                        if active.child.poll() is not None or time.monotonic() > deadline:
                            raise FinThesisError(
                                f"{self.label} did not start. Check ft studio doctor and retry."
                            )
                        time.sleep(0.15)
            except Exception:
                if self.process:
                    self.process.stop()
                    self.process = None
                self.status = Status(
                    state="failed",
                    project_id=identity,
                    message=f"Could not start {self.label}. Check ft studio doctor.",
                )
                raise
            opened = False
            if browser:
                with suppress(OSError, webbrowser.Error):
                    opened = webbrowser.open(active.redirect.as_uri(), new=2)
            if not opened:
                print(
                    f"Open this private {self.label} redirect locally: {active.redirect}",
                    flush=True,
                )
            message = (
                f"Opening {self.label}."
                if opened
                else "Open the private redirect file shown in the Studio terminal."
            )
            self.status = Status(
                state="ready",
                project_id=identity,
                instance=instance,
                url=active.base + route,
                message=message,
            )
            return self.status

    def stop(self) -> Status:
        with self.lock:
            identity = self.status.project_id
            if self.process:
                self.status = Status(
                    state="stopping",
                    project_id=identity,
                    message=f"Stopping {self.label} and its kernels.",
                )
                self.process.stop()
                self.process = None
            self.status = Status(
                state="stopped", project_id=identity, message=f"{self.label} is stopped."
            )
            return self.status


_servers: dict[tuple[int, str], Server] = {}


async def shutdown(context: ApplicationContext) -> None:
    owned = [_servers.pop(key) for key in list(_servers) if key[0] == id(context)]
    await asyncio.gather(*(asyncio.to_thread(server.stop) for server in owned))


def router(context: ApplicationContext, *, browser: bool) -> APIRouter:
    from fastapi import APIRouter

    api = APIRouter(prefix="/projects/{project_id}/lab")

    @api.post("/open")
    async def launch(project_id: UUID, body: Open) -> Status:
        registry = await selected_registry_id(context.paths.root)
        await asyncio.to_thread(projects.resolve, context.paths, str(project_id))
        server = _servers.setdefault((id(context), str(project_id)), Server(str(project_id)))
        return await asyncio.to_thread(server.open, context, registry, body.notebook, browser)

    @api.get("/status")
    def status(project_id: UUID) -> Status:
        return _servers.get((id(context), str(project_id)), Server(str(project_id))).inspect()

    @api.post("/stop")
    def stop(project_id: UUID, body: Stop) -> Status:
        return _servers.get((id(context), str(project_id)), Server(str(project_id))).stop()

    return api


def run_cli(
    server: Server, context: ApplicationContext, notebook: str | None, browser: bool
) -> int:
    with database_environment(testing=context.testing):
        registry = asyncio.run(selected_registry_id(context.paths.root))
    try:
        server.open(context, registry, notebook, browser)
        assert server.process
        print(f"Save your work before pressing Ctrl+C to stop {server.label}.", flush=True)
        return server.process.child.wait()
    except KeyboardInterrupt:
        # A foreground editor owns no processing run or recovery receipt.
        return 0
    finally:
        server.stop()


def open_cli(
    context: ApplicationContext,
    project_id: str,
    notebook: str | None,
    *,
    browser: bool = True,
) -> int:
    project = projects.resolve(context.paths, project_id)
    if notebook is not None and not notebook.startswith("notebooks/"):
        notebook = "notebooks/" + notebook
    return run_cli(Server(project.id), context, notebook, browser)
