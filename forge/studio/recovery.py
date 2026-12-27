"""What is wrong with the registry, and the restart that can be offered from Studio.

These routes work while the registry is unavailable. Looking is read-only, and
nothing here creates, replaces or repairs a database.
"""

import asyncio
import json
import os
import shlex
import shutil
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict

from forge.shared.database.connection import database_dsn
from forge.shared.database.migrations import NewerRegistryError
from forge.shared.database.status import DatabaseInspectionError, inspect_database
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipError, WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import lab

State = Literal["ok", "restart", "update", "missing", "busy", "damaged", "newer", "different"]
RESUME = "FINTHESIS_STUDIO_RESUME"


class DatabaseHealth(BaseModel):
    state: State
    title: str = ""
    detail: str = ""
    command: str = ""


class RunningWork(BaseModel):
    notebooks: list[str]
    jobs: list[str]
    available: bool
    command: str


class StudioRestart(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    saved: bool = False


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

    def __init__(self, request: Callable[[], None]) -> None:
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


def health(context: ApplicationContext, started_with: str | None) -> DatabaseHealth:
    """Classify the selected registry against the one Studio started with."""
    name = "Testing" if context.testing else "Production"
    try:
        found = inspect_database(project_root=context.paths.root, testing=context.testing)
    except DatabaseInspectionError as error:
        cause = error.__cause__
        text = str(cause).lower()
        if isinstance(cause, sqlite3.Error) and ("locked" in text or "busy" in text):
            return DatabaseHealth(
                state="busy",
                title="Your database is busy",
                detail="Another program is using it. Wait for it to finish, then check again.",
            )
        if isinstance(cause, NewerRegistryError):
            return DatabaseHealth(
                state="newer",
                title="Your database is newer than this Studio",
                detail="A newer FinThesis updated it. Update FinThesis, then restart Studio. "
                "Nothing was changed.",
            )
        if error.stage == "identity":
            return DatabaseHealth(
                state="different",
                title="This is a different database",
                detail=f"The file is not a {name} database. Put your own back, then check again.",
            )
        return DatabaseHealth(
            state="damaged",
            title="Your database is damaged",
            detail="Studio could not read it, and has not changed or repaired it. "
            "Restore it from a backup you trust, then check again.",
            command=command(context, "database", "status"),
        )
    if not found.initialized:
        there = Path(database_dsn(context.paths.root, testing=context.testing)).exists()
        return DatabaseHealth(
            state="missing",
            title="There is no database yet",
            detail=(
                f"The {name} database file is empty. "
                if there
                else f"The {name} database file does not exist. "
            )
            + "Studio never creates one by itself. If you expected your data here, find the file "
            "first. To start a new one, run this in a terminal, then check again.",
            command=command(context, "database", "migrate"),
        )
    if started_with and found.database_id != started_with:
        return DatabaseHealth(
            state="different",
            title="This is a different database",
            detail="It is not the one Studio started with. Put that one back, then check again. "
            "To use this one instead, restart Studio from a terminal.",
            command=command(context, "studio", "restart"),
        )
    if found.pending:
        count = len(found.pending)
        return DatabaseHealth(
            state="update",
            title="Your database needs an update",
            detail=f"{count} update{'s are' if count > 1 else ' is'} waiting. "
            "Studio backs up your database before changing it.",
        )
    if found.missing_schemas:
        return DatabaseHealth(
            state="damaged",
            title="Your database is damaged",
            detail="Parts of it are missing. Studio has not changed or repaired it. "
            "Restore it from a backup you trust, then check again.",
            command=command(context, "database", "status"),
        )
    if not started_with:
        return DatabaseHealth(
            state="restart",
            title="Studio needs a restart",
            detail="Your database is ready, but Studio started before it was.",
        )
    return DatabaseHealth(state="ok")


def writing(context: ApplicationContext) -> bool:
    """Whether something holds the workspace, such as a database update."""
    lock = WorkspaceOwnership(context.paths)
    try:
        lock.acquire()
    except OwnershipError:
        return True
    lock.release()
    return False


def router(info: Started, context: ApplicationContext, restarter: Restarter | None) -> APIRouter:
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

    @api.get("")
    def state() -> DatabaseHealth:
        return health(context, info.registry)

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
        if busy := await asyncio.to_thread(jobs):
            raise HTTPException(409, "Wait for these to finish first: " + ", ".join(busy) + ".")
        open_now = await asyncio.to_thread(servers)
        if open_now and not body.saved:
            raise HTTPException(409, "Save your open notebooks, then confirm the restart.")
        for environment, server in open_now:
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
        after.add_task(restarter.request)

    return api
