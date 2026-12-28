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
from pydantic import BaseModel, ConfigDict, Field

from forge.shared.database.migrations import NewerRegistryError
from forge.shared.database.status import DatabaseInspectionError, inspect_database
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipError, WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import database_setup, lab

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


# Per checkout and environment, for as long as this process lives.
_failures: dict[tuple[Path, bool], str] = {}
_waiting: dict[tuple[Path, bool], str] = {}
# A database this process made itself is not a stranger to it.
_made: dict[tuple[Path, bool], str] = {}
_notices: dict[tuple[Path, bool], str] = {}


def _key(context: ApplicationContext) -> tuple[Path, bool]:
    return context.paths.root, context.testing


def notice(context: ApplicationContext) -> str:
    return _notices.get(_key(context), "")


def set_notice(context: ApplicationContext, text: str) -> None:
    _notices[_key(context)] = text


def _unreachable(detail: str) -> DatabaseHealth:
    return DatabaseHealth(
        state="unreachable",
        title="Studio cannot reach your database",
        detail=detail + " Nothing was changed.",
    )


def health(context: ApplicationContext, started_with: str | None) -> DatabaseHealth:
    """Classify the selected registry against the one Studio started with."""
    name = "Testing" if context.testing else "Production"
    if problem := database_setup.unreachable(context):
        return _unreachable(problem)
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
                detail="A newer FinThesis updated it. Update FinThesis, then start Studio again. "
                "Nothing was changed.",
            )
        if error.stage == "identity":
            return DatabaseHealth(
                state="different",
                title="This is a different database",
                detail=f"The file is not a {name} database. Put your own back, then check again. "
                "Nothing was changed.",
            )
        return DatabaseHealth(
            state="damaged",
            title="Your database is damaged",
            detail="Studio could not read it, and has not changed or repaired it. "
            "Restore it from a backup you trust, then check again.",
        )
    if not found.initialized:
        try:
            earlier, leftovers = database_setup.signs(context)
        except OSError as error:
            return _unreachable(f"Studio could not read {error.filename}.")
        if not earlier:
            return DatabaseHealth(
                state="missing",
                title="Studio could not set up your database"
                if _key(context) in _failures
                else "Setting up your database",
                detail=_failures.get(_key(context), ""),
                automatic=_key(context) not in _failures,
            )
        return DatabaseHealth(
            state="earlier",
            title=f"Your {name} database is missing",
            detail="Studio found signs of earlier data, so it has not created a new one. "
            + (
                "Move the journal files somewhere safe, or put their database back, "
                "then check again."
                if leftovers
                else "Put the database back and check again, or start with a new, empty one. "
                "Starting new leaves everything listed here as it is."
            ),
            found=earlier,
            can_start_new=not leftovers,
        )
    made_here = found.database_id == _made.get(_key(context))
    if started_with and found.database_id != started_with and not made_here:
        return DatabaseHealth(
            state="different",
            title="This is a different database",
            detail="It is not the one Studio started with. Put that one back, then check again. "
            "Restart Studio to use this one instead.",
        )
    if found.pending:
        count = len(found.pending)
        failed = _failures.get(_key(context), "")
        busy = _waiting.get(_key(context), "")
        waiting = f"{count} update{'s are' if count > 1 else ' is'} waiting."
        return DatabaseHealth(
            state="update",
            title="Your database could not be updated"
            if failed
            else "Your database needs an update",
            detail=" ".join(
                (waiting, failed or busy or "Studio backs up your database before changing it.")
            ),
            automatic=not failed and not busy,
        )
    if found.missing_schemas:
        return DatabaseHealth(
            state="damaged",
            title="Your database is damaged",
            detail="Parts of it are missing. Studio has not changed or repaired it. "
            "Restore it from a backup you trust, then check again.",
        )
    assert found.database_id
    database_setup.remember(context, found.database_id)
    if found.database_id != started_with:
        return DatabaseHealth(
            state="restart",
            title="Studio needs a restart",
            detail="Your database is ready, but Studio started before it was.",
        )
    return DatabaseHealth(state="ok", notice=notice(context))


def prepare(
    context: ApplicationContext,
    action: Literal["automatic", "retry", "new"] = "automatic",
    open_now: Callable[[], list[str]] = list,
) -> None:
    """Create or update the registry when that is safe. Never raises for its state.

    ``new`` is the reader's confirmed choice to start empty despite earlier data.
    """
    key = _key(context)
    try:
        with database_setup.one_at_a_time(context):
            _waiting.pop(key, None)
            if action != "automatic":
                _failures.pop(key, None)
            found = health(context, None)
            if (found.state == "missing" and found.automatic) or (
                action == "new" and found.state == "earlier" and found.can_start_new
            ):
                _made[key] = database_setup.create(context)
            elif found.state == "update" and found.automatic:
                saved = database_setup.update_when_free(context, open_now())
                _notices[key] = f"Your database was updated. A backup from before is in {saved}"
    except database_setup.InUse as error:
        # Nothing went wrong, so the next look may try again.
        _waiting[key] = str(error)
    except (FinThesisError, OSError, sqlite3.Error) as error:
        _failures[key] = (
            str(error)
            if isinstance(error, database_setup.SetupError)
            else "Studio could not set up the database. Check the disk and folder permissions."
        )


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

    def open_now() -> list[str]:
        return [label(*item) for item in servers()] + jobs_now()

    def jobs_now() -> list[str]:
        return [label for work in (restarter.work if restarter else []) for label in work.jobs()]

    @api.get("")
    def state() -> DatabaseHealth:
        return health(context, info.registry)

    @api.post("/setup")
    async def setup(body: Setup) -> DatabaseHealth:
        await asyncio.to_thread(prepare, context, body.action, open_now)
        return await asyncio.to_thread(health, context, info.registry)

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
