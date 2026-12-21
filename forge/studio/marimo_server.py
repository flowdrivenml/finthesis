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
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.lab import Open, Process, Server, Status, Stop, run_cli
from forge.studio.lab_profile import ensure_private, profile
from forge.studio.marimo_profile import configure

if TYPE_CHECKING:
    from fastapi import APIRouter


class MarimoProcess(Process):
    @property
    def redirect(self) -> Path:
        return self.runtime / "open.html"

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
    names = [name for name in editors.notebooks(project) if name.endswith(".py")]
    if notebook is None and len(names) == 1:
        return "notebooks/" + names[0]
    if notebook is not None and notebook.removeprefix("notebooks/") in names:
        return "notebooks/" + notebook.removeprefix("notebooks/")
    raise FinThesisError("Choose one existing marimo notebook from this project.")


class MarimoServer(Server):
    label = "marimo"

    def __init__(self, project_id: str, notebook: str) -> None:
        super().__init__(project_id)
        self.notebook = notebook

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
        lock: int,
    ) -> Process:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base = f"http://127.0.0.1:{port}/ft-{instance}/"
        folder = runtime.parent.parent / "settings"
        env = configure(context, project, registry, folder)
        secret = secrets.token_urlsafe(40)
        # Native password login via an owner-only file keeps secrets out of URLs,
        # arguments, Studio JSON, history and process output.
        token_file = runtime / "password"
        token_file.write_text(secret)
        token_file.chmod(0o600)
        redirect = runtime / "open.html"
        redirect.write_text(
            '<!doctype html><meta name="referrer" content="no-referrer"><title>FinThesis Research</title>'
            f'<form method="post" action="{base}auth/login"><input name="password" type="hidden" value="{secret}">'
            "<button>Open marimo</button></form><script>document.forms[0].submit()</script>"
        )
        redirect.chmod(0o600)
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
                str(project.directory / self.notebook),
            ]
        )
        child = subprocess.Popen(
            argv,
            cwd=folder,
            env=env,
            pass_fds=(lock,),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return MarimoProcess(child, runtime, instance, project, registry, base)


class Session(Status):
    notebook: str


class End(Stop):
    notebook: str | None = None


_servers: dict[tuple[int, str, str], MarimoServer] = {}


async def shutdown(context: ApplicationContext) -> None:
    owned = [_servers.pop(key) for key in list(_servers) if key[0] == id(context)]
    await asyncio.gather(*(asyncio.to_thread(server.stop) for server in owned))


def router(context: ApplicationContext, *, browser: bool) -> APIRouter:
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
        registry = await selected_registry_id(context.paths.root)
        project = await asyncio.to_thread(projects.resolve, context.paths, str(project_id))
        path = await asyncio.to_thread(choose, project, body.notebook)
        key = (id(context), project.id, path)
        server = _servers.pop(key, None) or MarimoServer(project.id, path)
        _servers[key] = server
        return await asyncio.to_thread(server.open, context, registry, path, browser)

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
) -> int:
    project = projects.resolve(context.paths, project_id)
    path = choose(project, notebook)
    return run_cli(MarimoServer(project.id, path), context, path, browser)
