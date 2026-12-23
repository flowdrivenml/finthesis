"""Find local development apps and open a research project in one.

The browser names a tool and a project. The program, its arguments, the folder
and the environment are all chosen here, and nothing is run through a shell.
Nothing is installed, updated or written into the project.
"""

import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from forge.historical.engine.monitor import child_environment, terminal_command
from forge.lab import environments, projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.tracking import storage_paths

type AppStatus = Literal["built_in", "installed", "found", "not_found"]
type AppKind = Literal["editor", "terminal", "service", "program"]


@dataclass(frozen=True)
class App:
    id: str
    kind: AppKind
    site: str
    programs: tuple[str, ...] = ()
    # Looked up only on macOS, where applications are usually not on PATH.
    bundle: str = ""
    package: str = ""


APPS = (
    App("marimo", "service", "https://marimo.io", package="marimo"),
    App("jupyterlab", "service", "https://jupyter.org", package="jupyterlab"),
    App("mlflow", "service", "https://mlflow.org", package="mlflow"),
    App("optuna", "service", "https://optuna.org", package="optuna"),
    App(
        "vscode",
        "editor",
        "https://code.visualstudio.com",
        ("code",),
        "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code",
    ),
    App(
        "cursor",
        "editor",
        "https://cursor.com",
        ("cursor",),
        "/Applications/Cursor.app/Contents/Resources/app/bin/cursor",
    ),
    App("neovim", "editor", "https://neovim.io", ("nvim",)),
    App("terminal", "terminal", ""),
    App("ghostty", "terminal", "https://ghostty.org", ("ghostty",)),
    App("konsole", "terminal", "https://konsole.kde.org", ("konsole",)),
    App("tmux", "program", "https://github.com/tmux/tmux", ("tmux",)),
    App("lazygit", "program", "https://github.com/jesseduffield/lazygit", ("lazygit",)),
    App("duckdb", "program", "https://duckdb.org", ("duckdb",)),
    App("quarto", "program", "https://quarto.org", ("quarto",)),
    App("typst", "program", "https://typst.app", ("typst",)),
)


class ToolboxApp(BaseModel):
    id: str
    kind: AppKind
    status: AppStatus
    version: str | None
    site: str
    # Whether "Open project in" can start it now.
    openable: bool


class Toolbox(BaseModel):
    desktop: bool
    reason: str
    apps: list[ToolboxApp]


class ToolboxSetting(BaseModel):
    name: str
    value: str


class ToolboxPlan(BaseModel):
    tool: str
    program: str
    folder: str
    settings: list[ToolboxSetting]
    notes: list[str]


class ToolboxOpening(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    project: UUID


def _desktop() -> str:
    """Empty when windows can open, else why they cannot."""
    if sys.platform == "darwin" or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"):
        return ""
    return (
        "Studio is running without a desktop session, for example over SSH, "
        "so it cannot open a window. Start Studio from the desktop to use this."
    )


def _program(app: App) -> str | None:
    for name in app.programs:
        if found := shutil.which(name):
            return os.path.abspath(found)
    if sys.platform == "darwin" and app.bundle and os.access(app.bundle, os.X_OK):
        return app.bundle
    return None


def _find(app: App) -> ToolboxApp:
    status: AppStatus = "not_found"
    release = None
    if app.package:
        try:
            release, status = version(app.package), "installed"
        except PackageNotFoundError:
            pass
    elif app.id == "terminal":
        status = "found" if terminal_command("default") else "not_found"
    elif _program(app):
        status = "found"
    openable = app.kind in ("editor", "terminal") and status == "found" and not _desktop()
    if openable and app.id == "neovim":
        openable = bool(terminal_command("default"))
    return ToolboxApp(
        id=app.id,
        kind=app.kind,
        status=status,
        version=release,
        site=app.site,
        openable=openable,
    )


def _shell() -> str:
    value = os.getenv("SHELL", "")
    return value if os.path.isabs(value) and os.access(value, os.X_OK) else "/bin/sh"


def _command(app: App, folder: Path) -> list[str]:
    if app.id == "terminal":
        return [*terminal_command("default"), _shell()]
    program = _program(app)
    if not program:
        raise FinThesisError("That app was not found. Choose Check again.")
    if app.id == "ghostty":
        return [program, f"--working-directory={folder}"]
    if app.id == "konsole":
        return [program, "--separate", "--workdir", str(folder)]
    if app.id == "neovim":
        prefix = terminal_command("default")
        if not prefix:
            raise FinThesisError("Neovim needs a desktop terminal, and none was found.")
        return [*prefix, program, "."]
    return [program, "--new-window", str(folder)]


@dataclass
class _Launch:
    command: list[str]
    folder: Path
    variables: dict[str, str]
    path_entry: str
    plan: ToolboxPlan


def _prepare(context: ApplicationContext, tool: str, project_id: UUID) -> _Launch:
    app = next((item for item in APPS if item.id == tool), None)
    if not app or app.kind not in ("editor", "terminal"):
        raise FinThesisError("Choose an editor or terminal from the Toolbox.")
    if reason := _desktop():
        raise FinThesisError(reason)
    project = projects.resolve(context.paths, str(project_id))
    chosen = environments.selected(project)
    python = environments.interpreter(context.paths, chosen)
    tracking = storage_paths(context)
    command = _command(app, project.directory)
    variables = {
        "MLFLOW_TRACKING_URI": tracking.mlflow_uri,
        "MLFLOW_ARTIFACT_ROOT": tracking.artifact_root,
    }
    if (python.parent.parent / "pyvenv.cfg").is_file():
        variables["VIRTUAL_ENV"] = str(python.parent.parent)
    notes = [
        "These apply to the app Studio starts. An app that is already running "
        "may hand the folder to its existing window and ignore them.",
        "A shell startup file can change PATH again. No editor settings are written.",
    ]
    if app.id == "terminal":
        notes.append("The default terminal opens your shell in the project folder.")
    if chosen == environments.STANDARD:
        notes.append(
            "Standard research is Studio's own Python. Use a project environment "
            "to install other packages."
        )
    return _Launch(
        command=command,
        folder=project.directory,
        variables=variables,
        path_entry=str(python.parent),
        plan=ToolboxPlan(
            tool=app.id,
            program=command[0],
            folder=str(project.directory),
            settings=[
                ToolboxSetting(name="Python", value=str(python)),
                ToolboxSetting(name="PATH", value=f"{python.parent} added at the front"),
                *(ToolboxSetting(name=name, value=value) for name, value in variables.items()),
            ],
            notes=notes,
        ),
    )


def _environment(launch: _Launch) -> dict[str, str]:
    env = child_environment()
    # Studio's own Python must not leak into the user's editor.
    for key in (
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "UV_PROJECT_ENVIRONMENT",
        "UV_PYTHON",
        "PIP_TARGET",
        "PIP_PREFIX",
        "PIP_PYTHON",
        "CONDA_PREFIX",
    ):
        env.pop(key, None)
    own = str(Path(sys.executable).parent) if sys.prefix != sys.base_prefix else ""
    path = [p for p in env.get("PATH", os.defpath).split(os.pathsep) if p and p != own]
    env["PATH"] = os.pathsep.join([launch.path_entry, *path])
    env.update(launch.variables)
    return env


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/toolbox")

    @routes.get("")
    def toolbox() -> Toolbox:
        reason = _desktop()
        return Toolbox(desktop=not reason, reason=reason, apps=[_find(app) for app in APPS])

    @routes.get("/{tool}/plan/{project_id}")
    def plan(tool: str, project_id: UUID) -> ToolboxPlan:
        return _prepare(context, tool, project_id).plan

    @routes.post("/open")
    def open_project(body: ToolboxOpening) -> ToolboxPlan:
        launch = _prepare(context, body.tool, body.project)
        try:
            # A new session, so closing Studio leaves the editor running.
            child = subprocess.Popen(
                launch.command,
                cwd=launch.folder,
                env=_environment(launch),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            raise FinThesisError(
                "The app could not be started. Check that it still runs."
            ) from None
        try:
            if child.wait(timeout=0.4):
                raise FinThesisError("The app closed immediately. Try starting it yourself.")
        except subprocess.TimeoutExpired:
            threading.Thread(target=child.wait, daemon=True).start()
        return launch.plan

    return routes
