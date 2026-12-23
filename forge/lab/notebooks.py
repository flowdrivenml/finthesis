"""Local notebook inventory and version-checked file operations. Never execute source."""

import ast
import hashlib
import json
import os
import stat
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from forge.lab import covers, editors, environments, handoff, projects
from forge.lab.projects import templates
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

type Action = Literal["rename", "duplicate", "delete", "move"]


@dataclass(frozen=True)
class Inspection:
    version: str
    inputs: tuple[str, ...]
    project_bound: bool


def _file(project: projects.Project, file: str) -> Path:
    if file not in editors.notebooks(project):
        raise FinThesisError("Choose an existing project notebook.")
    return project.directory / "notebooks" / file


def _inspect(source: bytes, file: str, project: projects.Project) -> Inspection:
    inputs: list[str] = []
    try:
        code = [source.decode()]
    except UnicodeError as exc:
        raise FinThesisError("Expected UTF-8 notebook source.") from exc
    if file.endswith(".ipynb"):
        try:
            doc = json.loads(source)
            code = ["".join(c["source"]) for c in doc["cells"] if c.get("cell_type") == "code"]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            raise FinThesisError("Check the Jupyter notebook format before modifying it.") from exc
    bound = False
    for cell in code:
        if project.id in cell or "forge.lab.handoff" in cell or "Research.open(" in cell:
            bound = True
        if "reopen" not in cell:
            continue
        try:
            tree = ast.parse(cell)
        except (SyntaxError, RecursionError):
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("_reopen", "_forge_reopen")
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                bound = True
                inputs.extend(handoff.describe_inputs(node.args[0].value))
    return Inspection(hashlib.sha256(source).hexdigest(), tuple(inputs), bound)


def inspect(project: projects.Project, file: str) -> Inspection:
    """Describe retained references only. Reopening performs the actual evidence checks."""
    return _inspect(templates.read_source(_file(project, file)), file, project)


def change(
    paths: ProjectPaths,
    project: projects.Project,
    file: str,
    version: str,
    action: Action,
    *,
    name: str = "",
    target: projects.Project | None = None,
    confirm: str = "",
) -> str | None:
    """Caller owns the workspace. Publish a complete copy before retiring the source."""
    source = _file(project, file)
    data = templates.read_source(source)
    checked = _inspect(data, file, project)
    if version != checked.version:
        raise FinThesisError("The notebook changed. Review the saved file again.")
    if action == "delete":
        if confirm != file:
            raise FinThesisError("Confirm deletion with the exact notebook filename.")
    elif action == "move":
        if target is None or target == project:
            raise FinThesisError("Choose another project.")
        if checked.project_bound:
            raise FinThesisError(
                "This notebook pins a project. Save a reusable template and review its inputs in the destination."
            )
    elif action not in ("duplicate", "rename"):
        raise FinThesisError("Choose a supported notebook action.")
    destination = target if action == "move" and target else project
    output = None
    with ExitStack() as stack:
        if action != "duplicate":
            stack.enter_context(editors.edit_guard(project, file))
        src = projects.open_directory(stack, source.parent)
        original = os.stat(file, dir_fd=src, follow_symlinks=False)
        if not stat.S_ISREG(original.st_mode):
            raise FinThesisError("Expected a regular notebook.")
        if action != "delete":
            projects.validate_name(name)
            output = name + source.suffix
            chosen = environments.override(project, file)
            if action == "move" and environments.selected(project) != environments.selected(
                destination
            ):
                chosen = environments.selected(project, file)
            if chosen:
                environments.interpreter(paths, chosen)
            parent = projects.checked_directory(stack, destination)
            with suppress(FileExistsError):
                os.mkdir("notebooks", dir_fd=parent)
            folder = projects.open_directory(stack, destination.directory / "notebooks")
            try:
                projects.publish_exclusive(folder, output, data.decode())
            except FileExistsError as exc:
                raise FinThesisError(
                    "That name is already in use. Choose another notebook name."
                ) from exc
            if chosen or environments.override(destination, output):
                environments.assign(paths, destination, chosen, output)
        if action != "duplicate":
            if templates.read_source(source) != data or not os.path.samestat(
                original, os.stat(file, dir_fd=src, follow_symlinks=False)
            ):
                raise FinThesisError("The source changed. Both copies have been retained.")
            os.unlink(file, dir_fd=src)
            environments.forget(project, file)
        covers.carry(project, file, destination, output, keep=action == "duplicate")
    return output
