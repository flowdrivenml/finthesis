"""What is wrong with the registry, and the restart that can be offered from Studio.

These routes work while the registry is unavailable. Looking is read-only, and
nothing here creates, replaces or repairs a database.
"""

import asyncio
import json
import os
import shlex
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipError, WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import lab

State = Literal[
    "ok",
    "restart",
    "update",
    "missing",
    "earlier",
    "busy",
    "damaged",
    "unreachable",
    "newer",
    "different",
]
RESUME = "FINTHESIS_STUDIO_RESUME"


class DatabaseHealth(BaseModel):
    state: State
    title: str = ""
    detail: str = ""
    # What suggests earlier data, when there is no database.
    found: list[str] = Field(default_factory=list[str])
    can_start_new: bool = False
    # Studio should set up or update now, without asking.
    automatic: bool = False
    # One thing to tell the reader, such as where a backup is.
    notice: str = ""


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["automatic", "retry", "new"] = "automatic"


class RunningWork(BaseModel):
    notebooks: list[str]
    jobs: list[str]
    available: bool
    command: str


class StudioRestart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    saved: bool = False
    automatic: bool = False


class Started(Protocol):
    """The part of Studio's context these routes rely on."""

    registry: str | None


@dataclass(frozen=True)
class Work:
    """What one environment served by this process has open."""

    context: ApplicationContext
    jobs: Callable[[], list[str]]


class Restarter:
    """Shared by every environment this Studio process serves."""

    def __init__(self, request: Callable[[bool], None]) -> None:
        self.request = request
        self.work: list[Work] = []


def command(context: ApplicationContext, *arguments: str) -> str:
    """A line the reader can paste into a terminal."""
    installed = Path(sys.executable).with_name("ft")
    program = "ft" if shutil.which("ft") else str(installed)
    flag = "--testing" if context.testing else "--production"
    return shlex.join([program, "--project-root", str(context.paths.root), *arguments, flag])


def relaunch_command(context: ApplicationContext, port: int) -> list[str]:
    """``ft studio restart`` for this checkout, environment and port."""
    settings = ["--config", str(context.settings_file)] if context.settings_file else []
    return [
        sys.executable,
        "-P",
        "-c",
        "import sys; from forge.cli.main import main; sys.exit(main())",
        "--project-root",
        str(context.paths.root),
        *settings,
        "studio",
        "restart",
        "--testing" if context.testing else "--production",
        "--port",
        str(port),
        "--no-browser",
    ]


def relaunch(command_line: list[str], resume: dict[str, Any]) -> None:
    """Replace this process, handing the sign-in secrets over a private pipe."""
    reader, writer = os.pipe()
    os.write(writer, json.dumps(resume).encode())
    os.close(writer)
    os.set_inheritable(reader, True)
    os.environ[RESUME] = str(reader)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(command_line[0], command_line)


def take_resume(context: ApplicationContext) -> dict[str, Any]:
    """Read once what the replaced process left, and forget where it was."""
    handle = os.environ.pop(RESUME, "")
    if not handle.isdecimal():
        return {}
    try:
        with os.fdopen(int(handle), "rb") as pipe:
            resume = json.loads(pipe.read(4096))
    except (OSError, ValueError):
        return {}
    if not isinstance(resume, dict):
        return {}
    found = cast("dict[str, Any]", resume)
    if (found.get("root"), found.get("testing")) != (str(context.paths.root), context.testing):
        return {}
    return found


_notices: dict[tuple[Path, bool], str] = {}


def notice(context: ApplicationContext) -> str:
    return _notices.get((context.paths.root, context.testing), "")


def set_notice(context: ApplicationContext, text: str) -> None:
    _notices[context.paths.root, context.testing] = text


def writing(context: ApplicationContext) -> bool:
    """Whether something holds the workspace, such as a database update."""
    lock = WorkspaceOwnership(context.paths)
    try:
        lock.acquire()
    except OwnershipError:
        return True
    lock.release()
    return False


def router(
    info: Started,
    context: ApplicationContext,
    restarter: Restarter | None,
    *,
    restarted: bool = False,
) -> APIRouter:
    api = APIRouter(prefix="/recovery")

    def servers() -> list[tuple[str, lab.Server]]:
        return [
            (work.context.testing and "Testing" or "Production", server)
            for work in (restarter.work if restarter else [])
            for server in lab.owned(work.context)
            if server.inspect().state != "stopped"
        ]

    def jobs() -> list[str]:
        found = [label for work in (restarter.work if restarter else []) for label in work.jobs()]
        if not found and writing(context):
            found = ["A task that is writing to your workspace"]
        return found

    def label(environment: str, server: lab.Server) -> str:
        editor = "JupyterLab" if server.editor == "jupyter" else "marimo"
        return " · ".join(filter(None, (editor, server.notebook, environment)))

    @api.get("/running")
    def running() -> RunningWork:
        return RunningWork(
            notebooks=[label(*item) for item in servers()],
            jobs=jobs(),
            available=restarter is not None,
            command=command(context, "studio", "restart"),
        )

    @api.post("/restart", status_code=202)
    async def restart(body: StudioRestart, after: BackgroundTasks) -> None:
        if restarter is None:
            raise HTTPException(409, "Restart Studio from a terminal.")
        if body.automatic and restarted:
            raise HTTPException(409, "Studio restarted once already. Use Restart Studio.")
        if busy := await asyncio.to_thread(jobs):
            raise HTTPException(409, "Wait for these to finish first: " + ", ".join(busy) + ".")
        sessions = await asyncio.to_thread(servers)
        # Restarting by itself never closes a notebook.
        if sessions and (body.automatic or not body.saved):
            raise HTTPException(409, "Save your open notebooks, then confirm the restart.")
        for environment, server in sessions:
            try:
                closed = await asyncio.to_thread(server.close)
            except (FinThesisError, OSError) as error:
                raise HTTPException(409, "A notebook could not be closed.") from error
            if not closed:
                raise HTTPException(
                    409,
                    f"{label(environment, server)} did not close. Nothing was force-stopped. "
                    "Close it, then restart.",
                )
        after.add_task(restarter.request, body.automatic)

    return api
