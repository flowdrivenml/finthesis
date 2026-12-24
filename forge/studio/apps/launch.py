"""Open an installed app, in a research project when one is chosen.

The browser names an app and a project. The program, its arguments, the folder
and the environment are all chosen here, and nothing is run through a shell.
Nothing is written into the project.
"""

import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from forge.historical.engine.monitor import child_environment, terminal_command
from forge.lab import environments, projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.apps import discovery
from forge.studio.tracking import storage_paths

# Editors that need to be told not to reuse a window.
NEW_WINDOW = frozenset(("vscode", "cursor"))
# Opened by Studio's interface, not by starting a program.
PAGES = frozenset(("service", "notebook"))


class AppSetting(BaseModel):
    name: str
    value: str


class AppOpenPlan(BaseModel):
    tool: str
    program: str
    folder: str
    settings: list[AppSetting]
    notes: list[str]


@dataclass
class Launch:
    command: list[str]
    folder: Path
    variables: dict[str, str]
    path_entry: str
    plan: AppOpenPlan


def desktop_reason() -> str:
    """Empty when windows can open, else why they cannot."""
    if os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"):
        return ""
    return (
        "Studio is running without a desktop session, for example over SSH, "
        "so it cannot open a window. Start Studio from the desktop to use this."
    )


def _shell() -> str:
    value = os.getenv("SHELL", "")
    return value if os.path.isabs(value) and os.access(value, os.X_OK) else "/bin/sh"


def _terminal() -> list[str]:
    prefix = terminal_command("default")
    if not prefix:
        raise FinThesisError("This needs a desktop terminal, and none was found.")
    return prefix


def openable(found: discovery.Found) -> bool:
    """Whether Studio can start this program now."""
    opens = found.tool.open
    if opens in PAGES:
        return found.installed
    if opens == "none" or desktop_reason():
        return False
    if opens == "default_terminal":
        return bool(terminal_command("default"))
    if not (found.program or found.entry):
        return False
    if opens in ("console", "shell") or found.tool.id == "neovim":
        return bool(terminal_command("default"))
    return True


def _command(found: discovery.Found, folder: Path, chosen: bool) -> list[str]:
    tool, program, entry = found.tool, found.program, found.entry
    opens = tool.open
    if opens == "default_terminal":
        return [*_terminal(), _shell()]
    start = [program] if program else list(entry.command) if entry else []
    if not start:
        raise FinThesisError("That app was not found. Choose Check again.")
    if opens == "terminal":
        if tool.id == "ghostty":
            return [*start, f"--working-directory={folder}"]
        if tool.id == "konsole":
            return [*start, "--separate", "--workdir", str(folder)]
        return start
    if opens == "editor":
        if tool.id == "neovim":
            return [*_terminal(), *start, *(["."] if chosen else [])]
        if not chosen:
            return start
        flags = ["--new-window"] if tool.id in NEW_WINDOW else []
        return [*start, *flags, str(folder)]
    if opens == "console":
        return [*_terminal(), *start]
    if opens == "shell":
        return [*_terminal(), _shell()]
    if opens == "desktop":
        return [*_terminal(), *start] if entry and entry.terminal and not program else start
    raise FinThesisError("Studio opens this from its own pages.")


def prepare(
    context: ApplicationContext, scan: discovery.Scan, identity: str, project_id: UUID | None
) -> Launch:
    if reason := desktop_reason():
        raise FinThesisError(reason)
    project = projects.resolve(context.paths, str(project_id)) if project_id else None
    found = scan.tools.get(identity)
    other = scan.others.get(identity)
    if found and project:
        try:
            python = environments.interpreter(context.paths, environments.selected(project))
            found = discovery.in_environment(found, python)
        except (FinThesisError, OSError):
            pass
    if not other and not (found and openable(found) and found.tool.open not in PAGES):
        raise FinThesisError("That app cannot be opened. Choose Check again.")
    folder = project.directory if project else Path.home()
    variables: dict[str, str] = {}
    settings: list[AppSetting] = []
    notes: list[str] = []
    path_entry = ""
    if other:
        command = [*(_terminal() if other.terminal else []), *other.command]
    else:
        assert found
        command = _command(found, folder, project is not None)
        if found.tool.open in ("console", "shell") and found.program:
            path_entry = os.path.dirname(found.program)
        if found.entry and not found.program and "flatpak" in found.entry.command[0]:
            notes.append(
                "This is a Flatpak app. Its sandbox may not see these settings or your programs."
            )
    if project and not other:
        chosen = environments.selected(project)
        python = environments.interpreter(context.paths, chosen)
        tracking = storage_paths(context)
        variables = {
            "MLFLOW_TRACKING_URI": tracking.mlflow_uri,
            "MLFLOW_ARTIFACT_ROOT": tracking.artifact_root,
        }
        if (python.parent.parent / "pyvenv.cfg").is_file():
            variables["VIRTUAL_ENV"] = str(python.parent.parent)
        path_entry = str(python.parent)
        settings = [
            AppSetting(name="Python", value=str(python)),
            AppSetting(name="PATH", value=f"{python.parent} added at the front"),
            *(AppSetting(name=name, value=value) for name, value in variables.items()),
        ]
        notes += [
            "These apply to the app Studio starts. An app that is already running "
            "may hand the folder to its existing window and ignore them.",
            "A shell startup file can change PATH again. No editor settings are written.",
        ]
        if chosen == environments.STANDARD:
            notes.append(
                "Standard research is Studio's own Python. Use a project environment "
                "to install other packages."
            )
    return Launch(
        command=command,
        folder=folder,
        variables=variables,
        path_entry=path_entry,
        plan=AppOpenPlan(
            tool=identity,
            program=command[0],
            folder=str(folder),
            settings=settings,
            notes=notes,
        ),
    )


def clean_environment() -> dict[str, str]:
    """The user's environment without Studio's own Python."""
    env = child_environment()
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
    env["PATH"] = os.pathsep.join(path)
    return env


def environment(launch: Launch) -> dict[str, str]:
    env = clean_environment()
    if launch.path_entry:
        env["PATH"] = os.pathsep.join([launch.path_entry, env["PATH"]])
    env.update(launch.variables)
    return env


def start(launch: Launch) -> None:
    try:
        # A new session, so closing Studio leaves the app running.
        child = subprocess.Popen(
            launch.command,
            cwd=launch.folder,
            env=environment(launch),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        raise FinThesisError("The app could not be started. Check that it still runs.") from None
    try:
        if child.wait(timeout=0.4):
            raise FinThesisError("The app closed immediately. Try starting it yourself.")
    except subprocess.TimeoutExpired:
        threading.Thread(target=child.wait, daemon=True).start()
