"""Open a program in an editor or coding agent that is on this computer.

Each app is started in its own documented way, as a list of words. Nothing is
written into the project and no editor setting or plugin is touched.

- VS Code, Cursor: ``--goto file:line:column``
  https://code.visualstudio.com/docs/configure/command-line
- Zed: ``path:line:column``  https://zed.dev/docs/reference/cli
- PyCharm: ``--line N --column C file``
  https://www.jetbrains.com/help/pycharm/opening-files-from-command-line.html
- Neovim: ``+call cursor(line, column)``
"""

from __future__ import annotations

import json
import os
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from forge.historical.engine.monitor import terminal_command
from forge.lab import projects
from forge.lab.programs import manifest
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.apps import discovery, launch

# Editors can show a line. Coding agents open in the folder.
EDITORS = ("vscode", "cursor", "zed", "neovim", "pycharm")
AGENTS = ("claude-code", "codex", "opencode", "aider")
_REMEMBERED = ".favorite-apps.json"


class CodeApp(BaseModel):
    id: str
    name: str
    agent: bool
    favorite: bool


def _fits(tool: str, language: str) -> bool:
    return not (tool == "pycharm" and language == "rust")


def _favorites(context: ApplicationContext) -> dict[str, str]:
    with suppress(OSError, ValueError, TypeError):
        file = context.paths.root / "research" / _REMEMBERED
        return {str(k): str(v) for k, v in json.loads(file.read_bytes()).items()}
    return {}


def remember(context: ApplicationContext, language: str, tool: str) -> None:
    file = context.paths.root / "research" / _REMEMBERED
    temporary = file.with_name(file.name + ".tmp")
    temporary.write_text(json.dumps(_favorites(context) | {language: tool}) + "\n")
    os.replace(temporary, file)


def apps(context: ApplicationContext, scan: discovery.Scan, language: str) -> list[CodeApp]:
    favorite = _favorites(context).get(language, "")
    found: list[CodeApp] = []
    for identity in (*EDITORS, *AGENTS):
        tool = scan.tools.get(identity)
        if tool and _fits(identity, language) and launch.openable(tool):
            found.append(
                CodeApp(
                    id=identity,
                    name=tool.tool.name,
                    agent=identity in AGENTS,
                    favorite=identity == favorite,
                )
            )
    return found


def main_file(program: manifest.Program) -> str:
    """The file a person edits first."""
    item = program.manifest
    candidates = []
    if item and item.language == "sql":
        candidates = [item.query]
    elif item and item.language == "rust":
        candidates = ["src/main.rs"]
    elif item and item.language == "python":
        candidates = [word for word in item.run if word.endswith(".py")]
    for name in (*candidates, manifest.FILE):
        if (program.folder / name).is_file():
            return name
    return ""


def inside(folder: Path, file: str) -> Path:
    """A file of the program, refusing anything that leaves its folder."""
    target = (folder / file).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.is_file():
        raise FinThesisError(f"{file} is not a file of this program.")
    return target


def words(
    tool: str, start: list[str], folder: Path, file: Path | None, line: int | None, column: int
) -> list[str]:
    if tool in ("vscode", "cursor"):
        command = [*start, "--new-window", str(folder)]
        if file:
            command += ["--goto", f"{file}:{line}:{column}"] if line else [str(file)]
        return command
    if tool == "zed":
        place = ([f"{file}:{line}:{column}"] if line else [str(file)]) if file else []
        return [*start, str(folder), *place]
    if tool == "pycharm":
        at = ["--line", str(line), "--column", str(column)] if line else []
        return [*start, str(folder), *at, *([str(file)] if file else [])]
    if tool == "neovim":
        at = [f"+call cursor({int(line)}, {int(column)})"] if line else []
        return [*start, *at, str(file) if file else "."]
    return start


def open_in(
    context: ApplicationContext,
    scan: discovery.Scan,
    project: projects.Project,
    program: manifest.Program,
    tool: str,
    file: str = "",
    line: int | None = None,
    column: int = 1,
) -> None:
    item = program.manifest
    language = item.language if item else "other"
    found = scan.tools.get(tool)
    if tool not in (*EDITORS, *AGENTS) or not _fits(tool, language) or not found:
        raise FinThesisError("That app is not offered for this program.")
    prepared = launch.prepare(context, scan, tool, UUID(project.id))
    agent = tool in AGENTS
    # An agent starts where the project's guide is.
    folder = program.folder
    if agent and folder.is_relative_to(project.directory):
        folder = project.directory
    start = [found.program] if found.program else list(found.entry.command if found.entry else [])
    name = file or main_file(program)
    target = inside(program.folder, name) if name and not agent else None
    command = words(tool, start, folder, target, line, column)
    if agent or tool == "neovim":
        command = [*terminal_command("default"), *command]
    launch.start(replace(prepared, command=command, folder=folder))
    remember(context, language, tool)
