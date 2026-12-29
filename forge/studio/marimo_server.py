"""Authenticated marimo editing with independent, supervised project notebooks."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import socket
import subprocess
import sys
from contextlib import suppress
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import httpx

from forge.lab import editors, projects
from forge.lab.projects import imported
from forge.shared.database import old_registry
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.lab import Open, Process, Restart, Runtime, Server, Status, Stop, run_cli
from forge.studio.lab_profile import ensure_private, profile
from forge.studio.marimo_profile import configure

if TYPE_CHECKING:
    from fastapi import APIRouter


class MarimoProcess(Process):
    def login(self, client: httpx.Client) -> httpx.Response:
        return client.post(
            self.base + "auth/login", data={"password": (self.runtime / "password").read_text()}
        )

    def ready(self) -> bool:
        with suppress(httpx.HTTPError, ValueError):
            with httpx.Client(timeout=1, trust_env=False) as client:
                response = client.get(self.base + "health")
                return (
                    response.status_code == 200
                    and response.json() == {"status": "healthy"}
                    and self.child.poll() is None
                )
        return False


def choose(project: projects.Project, notebook: str | None) -> str:
    if notebook is not None and (target := imported.editable(project, notebook)):
        if target.suffix != ".py" or not editors.marimo_source(target.read_bytes()):
            raise FinThesisError("That file is not a marimo notebook.")
        return notebook
    names = [name for name in editors.notebooks(project) if name.endswith(".py")]
    if notebook is None and len(names) == 1:
        return "notebooks/" + names[0]
    if notebook is not None and notebook.removeprefix("notebooks/") in names:
        return "notebooks/" + notebook.removeprefix("notebooks/")
    raise FinThesisError("Choose one existing marimo notebook from this project.")


class MarimoServer(Server):
    label = "marimo"
    editor = "marimo"

    def __init__(self, project_id: str, notebook: str) -> None:
        super().__init__(project_id)
        self._notebook = notebook

    @property
    def notebook(self) -> str:
        return self._notebook

    def prepare(
        self, context: ApplicationContext, notebook: str | None
    ) -> tuple[projects.Project, list[str], str]:
        project = projects.resolve(context.paths, self.status.project_id)
        if choose(project, notebook) != self.notebook:
            raise FinThesisError("Notebook selection changed.")
        if find_spec("marimo") is None:
            raise FinThesisError("Run ./install.sh without --minimal to install marimo.")
        return project, [sys.executable, "-I", "-m", "marimo", "-q", "edit"], ""

    def directory(
        self, context: ApplicationContext, project: projects.Project, registry: str
    ) -> Path:
        key = hashlib.sha256(self.notebook.encode()).hexdigest()[:32]
        base = profile(context, project, registry)
        ensure_private(base)
        ensure_private(base / "marimo")
        return base / "marimo" / key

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
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base = f"http://127.0.0.1:{port}/ft-{instance}/"
        folder = runtime.parent.parent / "settings"
        env = configure(
            context, project, registry, folder, selected.executable, selected.environment
        )
        source = imported.editable(project, self.notebook)
        secret = secrets.token_urlsafe(40)
        token_file = runtime / "password"
        token_file.write_text(secret)
        token_file.chmod(0o600)
        argv.extend(
            [
                "--token",
                "--token-password-file",
                str(token_file),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--base-url",
                "/ft-" + instance,
                "--headless",
                "--skip-update-check",
                "--no-sandbox",
                "--config",
                "runtime.auto_instantiate=false",
                "--config",
                "ai.enabled=false",
                "--config",
                "completion.copilot=false",
                str(source or project.directory / self.notebook),
            ]
        )
        child = subprocess.Popen(
            argv,
            # An imported notebook finds its own files by relative paths.
            cwd=source.parent if source else folder,
            env=env,
            pass_fds=selected.descriptors,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return MarimoProcess(child, runtime, instance, project, registry, selected, base=base)


class Session(Status):
    notebook: str


class End(Stop):
    notebook: str | None = None


_servers: dict[tuple[int, str, str], MarimoServer] = {}


def owned(context: ApplicationContext) -> list[Server]:
    return [s for (owner, _, _), s in _servers.items() if owner == id(context)]


async def shutdown(context: ApplicationContext) -> None:
    owned = [_servers.pop(key) for key in list(_servers) if key[0] == id(context)]
    await asyncio.gather(*(asyncio.to_thread(server.stop) for server in owned))


def router(context: ApplicationContext) -> APIRouter:
    from fastapi import APIRouter

    api = APIRouter(prefix="/projects/{project_id}/marimo")

    def current(project_id: UUID, notebook: str | None) -> MarimoServer | None:
        return next(
            (
                s
                for (owner, pid, path), s in reversed(_servers.items())
                if owner == id(context)
                and pid == str(project_id)
                and (notebook is None or path == notebook)
            ),
            None,
        )

    @api.post("/open")
    async def launch(project_id: UUID, body: Open) -> Status:
        registry = old_registry.scope(context.paths.root, testing=context.testing)
        project = await asyncio.to_thread(projects.resolve, context.paths, str(project_id))
        path = await asyncio.to_thread(choose, project, body.notebook)
        key = (id(context), project.id, path)
        server = _servers.pop(key, None) or MarimoServer(project.id, path)
        _servers[key] = server
        return await asyncio.to_thread(server.open, context, registry, path)

    @api.post("/restart")
    async def restart(project_id: UUID, body: Restart) -> Status:
        registry = old_registry.scope(context.paths.root, testing=context.testing)
        if not body.notebook or not (server := current(project_id, body.notebook)):
            raise FinThesisError("Select an active marimo notebook.")
        return await asyncio.to_thread(
            server.open, context, registry, body.notebook, restart=body.instance
        )

    @api.get("/sessions")
    async def sessions(project_id: UUID) -> list[Session]:
        return [
            Session(**s.inspect().model_dump(), notebook=path)
            for (owner, pid, path), s in _servers.items()
            if owner == id(context) and pid == str(project_id) and s.status.state != "stopped"
        ]

    @api.get("/status")
    async def status(project_id: UUID, notebook: str | None = None) -> Status:
        server = current(project_id, notebook)
        return (
            server.inspect()
            if server
            else Status(state="stopped", project_id=str(project_id), message="marimo is stopped.")
        )

    @api.post("/stop")
    async def stop(project_id: UUID, body: End) -> Status:
        server = current(project_id, body.notebook)
        if not server:
            return Status(state="stopped", project_id=str(project_id), message="marimo is stopped.")
        return await asyncio.to_thread(server.stop)

    return api


def open_cli(
    context: ApplicationContext,
    project_id: str,
    notebook: str | None,
    *,
    browser: bool = True,
    override: str | None = None,
) -> int:
    project = projects.resolve(context.paths, project_id)
    path = choose(project, notebook)
    return run_cli(MarimoServer(project.id, path), context, path, browser, override)
