"""One supervised loopback JupyterLab per project and pinned Studio context."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from http.cookies import SimpleCookie
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel, ConfigDict

from forge.lab import editors, environments, projects
from forge.lab.projects import imported
from forge.shared.database import old_registry
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.startup.context import ApplicationContext
from forge.studio.lab_profile import diagnostics as diagnostics
from forge.studio.lab_profile import ensure_private, environment, profile

if TYPE_CHECKING:
    from fastapi import APIRouter
    from starlette.requests import Request
    from starlette.responses import Response


class Open(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebook: str | None = None


class Stop(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: Literal[True]


class Restart(Stop):
    instance: str
    notebook: str | None = None


class Status(BaseModel):
    state: Literal["stopped", "starting", "ready", "failed", "stopping"]
    project_id: str
    message: str
    url: str | None = None
    instance: str | None = None
    environment: str | None = None


class SessionInfo(Status):
    editor: Literal["marimo", "jupyter"]
    notebook: str | None


@dataclass(frozen=True)
class Runtime:
    environment: str
    executable: str
    descriptors: tuple[int, ...]


@dataclass
class Process:
    child: subprocess.Popen[bytes]
    runtime: Path
    instance: str
    project: projects.Project
    registry: str
    selected: Runtime
    guard: ExitStack | None = None
    base: str = ""

    def login(self, client: httpx.Client) -> httpx.Response:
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
        if self.guard:
            self.guard.close()
        shutil.rmtree(self.runtime, ignore_errors=True)


class LabProcess(Process):
    def login(self, client: httpx.Client) -> httpx.Response:
        record = json.loads((self.runtime / f"jpserver-{self.child.pid}.json").read_bytes())
        return client.get(
            self.base + "api/status", headers={"Authorization": "token " + record["token"]}
        )

    def ready(self) -> bool:
        if self.child.poll() is not None:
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
            # Verify the private child record and random base before authenticating.
            with httpx.Client(timeout=1, trust_env=False) as client:
                if client.get(base + "login").status_code == 200 and self.child.poll() is None:
                    self.base = base
                    return True
        return False


def destination(project: projects.Project, notebook: str | None) -> str:
    path = "lab/workspaces/ft-" + project.id
    if notebook is not None and imported.editable(project, notebook):
        # A folder used where it is becomes the server's own root.
        record = imported.record(project)
        name = notebook.removeprefix("source/") if record and record.folder else notebook
        return path + "/tree/" + quote(name)
    if notebook is not None:
        name = notebook.removeprefix("notebooks/")
        if notebook != "notebooks/" + name or name not in projects.notebooks(project):
            raise FinThesisError("Select an existing, regular project notebook.")
        path += "/tree/notebooks/" + quote(name, safe="")
    return path


class Server:
    label = "JupyterLab"
    editor: Literal["marimo", "jupyter"] = "jupyter"

    @property
    def notebook(self) -> str | None:
        """JupyterLab is project-wide. Other editors may bind a single file."""
        return None

    def __init__(self, project_id: str) -> None:
        self.lock = threading.Lock()
        self.process: Process | None = None
        self._routes: dict[str, str] = {}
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
        selected: Runtime,
    ) -> Process:
        argv.extend(
            [
                "--no-browser",
                "--ServerApp.port=0",
                "--ServerApp.use_redirect_file=False",
                "--ServerApp.port_retries=0",
                "--ServerApp.base_url=/ft-" + instance + "/",
                "--LabApp.default_url=/" + route,
                "--ServerApp.allow_remote_access=False",
                "--LabApp.extension_manager=readonly",
            ]
        )
        record = imported.record(project)
        child = subprocess.Popen(
            argv,
            cwd=record.folder if record and record.folder and record.trusted else project.directory,
            env=environment(
                context, project, registry, runtime, selected.executable, selected.environment
            ),
            pass_fds=selected.descriptors,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return LabProcess(child, runtime, instance, project, registry, selected)

    def directory(
        self, context: ApplicationContext, project: projects.Project, registry: str
    ) -> Path:
        return profile(context, project, registry)

    def open(
        self,
        context: ApplicationContext,
        registry: str,
        notebook: str | None,
        *,
        override: str | None = None,
        restart: str | None = None,
    ) -> Status:
        with self.lock, ExitStack() as session:
            identity = self.status.project_id
            if self.process and self.process.child.poll() is not None:
                self.process.stop()
                self.process = None
            if restart is not None and (not self.process or self.process.instance != restart):
                raise FinThesisError("Editor session changed. Review the current session first.")
            if not self.process:
                self.status = Status(
                    state="starting", project_id=identity, message=f"Starting {self.label}."
                )
            original = active = self.process
            try:
                owner = projects.resolve(context.paths, identity)
                file = self.notebook.removeprefix("notebooks/") if self.notebook else None
                editor_fd = session.enter_context(editors.session_lease(owner, file))
                project, argv, route = self.prepare(context, notebook)
                if project != owner:
                    raise FinThesisError("Research project moved during editor startup.")
                chosen = (
                    environments.selected(
                        project, notebook.removeprefix("notebooks/") if notebook else None
                    )
                    if override is None
                    else override
                )
                if active:
                    if (
                        active.registry != registry
                        or active.project != project
                        or not active.ready()
                    ):
                        raise FinThesisError(
                            f"{self.label} ownership or readiness changed. Stop {self.label} before retrying."
                        )
                    if restart is None:
                        if active.selected.environment != chosen:
                            raise FinThesisError(
                                f"Save your work in {self.label} and restart the session to use the selected Python environment."
                            )
                        return self.link(active, route)
                active = self._start(context, project, registry, argv, route, chosen, editor_fd)
            except BaseException:
                if original and self.process is original:
                    raise
                if self.process:
                    self.process.stop()
                    self.process = None
                self.status = Status(
                    state="failed",
                    project_id=identity,
                    message=f"Could not start {self.label}. Check ft studio doctor.",
                )
                raise
            self._routes.clear()
            return self.link(active, route)

    def _start(
        self,
        context: ApplicationContext,
        project: projects.Project,
        registry: str,
        argv: list[str],
        route: str,
        chosen: str,
        editor_fd: int,
    ) -> Process:
        """Reserve the interpreter before stopping an explicitly replaced session."""
        base = self.directory(context, project, registry)
        ensure_private(base)
        with ExitStack() as guard:
            executable, fd = guard.enter_context(environments.lease(context.paths, chosen))
            if self.process:
                self.process.stop()
                self.process = None
                self.status = Status(
                    state="starting", project_id=project.id, message=f"Restarting {self.label}."
                )
            argv[0] = str(executable)
            with acquire_file_lock(base / "server.lock") as lock:
                # The child retains the session, file and package locks even if Studio exits.
                descriptors = (lock.fileno(), editor_fd) + (() if fd is None else (fd,))
                runtime = Path(tempfile.mkdtemp(prefix="runtime-", dir=base))
                try:
                    active = self.launch(
                        context,
                        project,
                        registry,
                        argv,
                        route,
                        uuid4().hex,
                        runtime,
                        Runtime(chosen, str(executable), descriptors),
                    )
                except BaseException:
                    shutil.rmtree(runtime, ignore_errors=True)
                    raise
                active.guard = guard.pop_all()
            self.process = active
        deadline = time.monotonic() + 35
        while not active.ready():
            if active.child.poll() is not None or time.monotonic() > deadline:
                raise FinThesisError(
                    f"{self.label} did not start. Check the selected environment and retry."
                )
            time.sleep(0.15)
        return active

    def link(self, active: Process, route: str) -> Status:
        # Keep browser-supplied paths out of editor redirects. Each link resolves
        # only to an exact route checked by prepare() on this running process.
        key = uuid4().hex
        if len(self._routes) >= 128:
            del self._routes[next(iter(self._routes))]
        self._routes[key] = route
        self.status = Status(
            state="ready",
            project_id=self.status.project_id,
            instance=active.instance,
            environment=active.selected.environment,
            url=f"/api/v1/editor/{active.instance}/{key}",
            message=f"{self.label} is ready. If your browser blocked the tab, use the link below.",
        )
        return self.status

    def handoff(self, instance: str, key: str, registry: str) -> Response:
        """Use the verified child's native login and preserve its scoped cookies."""
        from starlette.responses import Response

        with self.lock:
            active = self.process
            if (
                not active
                or active.instance != instance
                or active.registry != registry
                or key not in self._routes
                or not active.ready()
            ):
                raise FinThesisError("Editor session changed. Reopen the notebook.")
            try:
                with httpx.Client(timeout=5, trust_env=False) as client:
                    login = active.login(client)
                if login.status_code not in (200, 302) or active.child.poll() is not None:
                    raise ValueError
                path = urlsplit(active.base).path.rstrip("/")
                response = Response(
                    status_code=303, headers={"Location": active.base + self._routes[key]}
                )
                for cookie in login.headers.get_list("set-cookie"):
                    if not any(
                        c["path"].rstrip("/") == path and c["httponly"]
                        for c in SimpleCookie(cookie).values()
                    ):
                        continue
                    response.headers.append("set-cookie", cookie)
                if "set-cookie" not in response.headers:
                    raise ValueError
                return response
            except (httpx.HTTPError, ValueError, KeyError, OSError):
                raise FinThesisError(
                    "Editor sign-in failed. Check ft studio doctor and retry."
                ) from None

    def close(self, seconds: float = 15) -> bool:
        """Stop only if the server leaves on request. It is never killed here."""
        with self.lock:
            if self.process and self.process.child.poll() is None:
                self.process.child.terminate()
                try:
                    self.process.child.wait(timeout=seconds)
                except subprocess.TimeoutExpired:
                    return False
        self.stop()
        return True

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


def owned(context: ApplicationContext) -> list[Server]:
    from forge.studio import marimo_server

    return [s for (owner, _), s in _servers.items() if owner == id(context)] + marimo_server.owned(
        context
    )


async def shutdown(context: ApplicationContext) -> None:
    owned = [_servers.pop(key) for key in list(_servers) if key[0] == id(context)]
    await asyncio.gather(*(asyncio.to_thread(server.stop) for server in owned))


def router(context: ApplicationContext) -> APIRouter:
    from fastapi import APIRouter

    routes = APIRouter()
    api = APIRouter(prefix="/projects/{project_id}/lab")

    @routes.get("/editor/sessions")
    async def sessions() -> list[SessionInfo]:
        return [
            SessionInfo(
                **status.model_dump(),
                editor=server.editor,
                notebook=server.notebook,
            )
            for server in owned(context)
            if (status := server.inspect()).state != "stopped"
        ]

    @api.post("/restart")
    async def restart(project_id: UUID, body: Restart) -> Status:
        registry = old_registry.scope(context.paths.root, testing=context.testing)
        server = _servers.get((id(context), str(project_id)))
        if not server:
            raise FinThesisError("JupyterLab is no longer running.")
        return await asyncio.to_thread(
            server.open, context, registry, body.notebook, restart=body.instance
        )

    @api.post("/open")
    async def launch(project_id: UUID, body: Open) -> Status:
        registry = old_registry.scope(context.paths.root, testing=context.testing)
        await asyncio.to_thread(projects.resolve, context.paths, str(project_id))
        server = _servers.setdefault((id(context), str(project_id)), Server(str(project_id)))
        return await asyncio.to_thread(server.open, context, registry, body.notebook)

    @api.get("/status")
    def status(project_id: UUID) -> Status:
        return _servers.get((id(context), str(project_id)), Server(str(project_id))).inspect()

    @api.post("/stop")
    def stop(project_id: UUID, body: Stop) -> Status:
        return _servers.get((id(context), str(project_id)), Server(str(project_id))).stop()

    routes.include_router(api)
    return routes


async def foreground(server: Server, registry: str, browser: bool) -> int:
    """Issue a one-use editor link for CLI sessions without requiring Studio."""
    import socket

    import uvicorn
    from starlette.applications import Starlette
    from starlette.routing import Route

    from forge.studio.session import Session, open_or_print, wait_for_start

    active = server.process
    assert active and server.status.url
    key = server.status.url.rsplit("/", 1)[-1]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        session = Session(listener.getsockname()[1])

        async def launch(request: Request) -> Response:
            if challenge := await session.authorize(request):
                return challenge
            response = await asyncio.to_thread(server.handoff, active.instance, key, registry)
            response.status_code = 204
            response.headers["Cache-Control"] = "no-store"
            return response

        app = Starlette(routes=[Route("/_start", launch, methods=["GET", "POST"])])
        bridge = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                log_level="warning",
                proxy_headers=False,
                ws="none",
                server_header=False,
            )
        )
        task = asyncio.create_task(bridge.serve(sockets=[listener]))
        try:
            await wait_for_start(bridge, task)
            print(f"Save your work before pressing Ctrl+C to stop {server.label}.", flush=True)
            await asyncio.to_thread(open_or_print, session.issue(), browser=browser)
            while active.child.poll() is None and not task.done():
                await asyncio.wait({task}, timeout=0.5)
            if task.done():
                await task
            return active.child.returncode or 0
        finally:
            bridge.should_exit = True
            if not task.done():
                await task


def run_cli(
    server: Server,
    context: ApplicationContext,
    notebook: str | None,
    browser: bool,
    override: str | None = None,
) -> int:
    with database_environment(testing=context.testing):
        registry = old_registry.scope(context.paths.root, testing=context.testing)
    try:
        server.open(context, registry, notebook, override=override)
        return asyncio.run(foreground(server, registry, browser))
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
    override: str | None = None,
) -> int:
    project = projects.resolve(context.paths, project_id)
    if notebook is not None and not notebook.startswith("notebooks/"):
        notebook = "notebooks/" + notebook
    return run_cli(Server(project.id), context, notebook, browser, override)
