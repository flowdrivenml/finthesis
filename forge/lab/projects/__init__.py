"""Local research projects. Discovery never imports project code or notebook tools."""

import json
import os
import re
import stat
import sys
import tomllib
from collections import Counter
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from importlib.util import find_spec
from itertools import islice
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel

from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

RESEARCH_KERNEL = {
    "display_name": "FinThesis Research",
    "language": "python",
    "name": "finthesis-research",
}


class _Identity(BaseModel):
    id: UUID
    name: str


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    directory: Path


@dataclass(frozen=True)
class Issue:
    directory: Path
    reason: str


@dataclass(frozen=True)
class Inventory:
    projects: tuple[Project, ...]
    issues: tuple[Issue, ...]


def _validate(name: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name):
        raise FinThesisError(
            "Use letters, digits, hyphens or underscores, starting with a letter or digit."
        )
    # Reserve UUIDs for unambiguous lookup even when a project changes name.
    try:
        UUID(name)
    except ValueError:
        return
    raise FinThesisError("UUIDs are reserved for project identities.")


validate_name = _validate


def _directory(stack: ExitStack, path: Path, *, create: bool = False) -> int:
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(path.anchor, flags)
    stack.callback(os.close, fd)
    for part in path.parts[1:]:
        try:
            fd = os.open(part, flags, dir_fd=fd)
        except FileNotFoundError:
            if not create:
                raise
            with suppress(FileExistsError):
                os.mkdir(part, dir_fd=fd)
            fd = os.open(part, flags, dir_fd=fd)
        stack.callback(os.close, fd)
    return fd


def _descriptor(directory: Path, fd: int) -> tuple[Project, dict[str, Any]]:
    descriptor = os.open("project.toml", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise FinThesisError("Expected a regular project.toml file.")
        try:
            document = tomllib.load(stream)
            version = document.get("schema_version")
            if type(version) is not int:
                raise FinThesisError("Expected an integer project.toml schema version.")
            if version != 1:
                raise FinThesisError("Unsupported project.toml schema version.")
            project = _Identity.model_validate(document.get("project"))
        except (ValueError, RecursionError) as error:
            raise FinThesisError("Invalid project.toml descriptor.") from error
    validate_project_name(project.name)
    return Project(str(project.id), project.name, directory), document


def _read(directory: Path, fd: int) -> Project:
    return _descriptor(directory, fd)[0]


def configuration(project: Project) -> dict[str, Any]:
    """Read the validated descriptor, including optional project metadata."""
    with ExitStack() as stack:
        current, document = _descriptor(project.directory, _directory(stack, project.directory))
        if current != project:
            raise FinThesisError("Project changed during selection.")
        return document


def _names(fd: int, limit: int | None) -> list[str]:
    with os.scandir(fd) as entries:
        names = [entry.name for entry in islice(entries, None if limit is None else limit + 1)]
    if limit is not None and len(names) > limit:
        raise FinThesisError("Directory exceeds the local inventory limit.")
    return sorted(names)


def notebooks(project: Project, *, include_python: bool = False) -> tuple[str, ...]:
    """List regular local notebooks, without opening their contents."""
    with ExitStack() as stack:
        fd = _checked(stack, project)
        try:
            folder = os.open("notebooks", os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            return ()
        stack.callback(os.close, folder)
        return tuple(
            name
            for name in _names(folder, 4096)
            if (name.endswith(".ipynb") or (include_python and name.endswith(".py")))
            and stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode)
        )


def validate_project_name(name: str) -> None:
    _validate(name)
    if name.casefold() == "templates":
        raise FinThesisError("The templates directory is reserved for shared research templates.")


def root(paths: ProjectPaths) -> Path:
    return paths.root / "research"


def discover(paths: ProjectPaths, *, limit: int | None = None) -> Inventory:
    """List direct managed children, retaining conflicts for diagnosis."""
    base = root(paths)
    projects: list[Project] = []
    issues: list[Issue] = []
    with ExitStack() as stack:
        try:
            fd = _directory(stack, base)
        except FileNotFoundError:
            return Inventory((), ())
        for name in _names(fd, limit):
            if name.casefold() == "templates" or name.startswith("."):
                continue
            directory = base / name
            try:
                mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                if stat.S_ISLNK(mode):
                    raise FinThesisError("Linked project directories are unsupported.")
                if not stat.S_ISDIR(mode):
                    continue
                with ExitStack() as child:
                    projects.append(_read(directory, _directory(child, directory)))
            except FileNotFoundError:
                continue
            except (FinThesisError, OSError) as error:
                issues.append(Issue(directory, str(error)))
    counts = Counter(p.id for p in projects)
    issues.extend(
        Issue(p.directory, f"Duplicate project UUID {p.id}") for p in projects if counts[p.id] > 1
    )
    return Inventory(tuple(projects), tuple(issues))


def resolve(paths: ProjectPaths, selector: str) -> Project:
    projects = discover(paths).projects
    matches = [p for p in projects if selector in (p.id, p.name)]
    if not matches:
        raise FinThesisError("Unknown research project. Check ft research list.")
    identity = matches[0].id
    if sum(p.id == identity for p in projects) > 1:
        raise FinThesisError("Duplicate project UUID. Check ft research list.")
    if len(matches) > 1:
        raise FinThesisError("Ambiguous project name. Use the project UUID.")
    return matches[0]


def _publish(fd: int, name: str, content: str) -> None:
    """Link the complete staged inode only if the destination does not exist."""
    temp = f".{uuid4()}.tmp"
    handle = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
    finally:
        os.unlink(temp, dir_fd=fd)


def descriptor(project: Project, *, description: str = "", kind: str = "") -> str:
    text = f'schema_version = 1\n\n[project]\nid = "{project.id}"\nname = "{project.name}"\n'
    if description:
        value = json.dumps(description, ensure_ascii=False).replace("\x7f", "\\u007f")
        text += f"description = {value}\n"
    if kind:
        text += f"kind = {json.dumps(kind)}\n"
    return text


def initialize(paths: ProjectPaths, name: str, *, description: str = "", kind: str = "") -> Project:
    validate_project_name(name)
    if any(p.name == name for p in discover(paths).projects):
        raise FinThesisError("Project name already exists.")
    project = Project(str(uuid4()), name, root(paths) / name)
    text = descriptor(project, description=description, kind=kind)
    with ExitStack() as stack:
        parent = _directory(stack, root(paths), create=True)
        os.mkdir(name, dir_fd=parent)
        fd = _directory(stack, project.directory)
        try:
            _publish(fd, "project.toml", text)
        except BaseException:
            with suppress(OSError):
                if os.path.samestat(
                    os.fstat(fd), os.stat(name, dir_fd=parent, follow_symlinks=False)
                ):
                    os.rmdir(name, dir_fd=parent)
            raise
    return project


def _checked(stack: ExitStack, project: Project) -> int:
    fd = _directory(stack, project.directory)
    if _read(project.directory, fd) != project:
        raise FinThesisError("Project changed during selection.")
    return fd


def notebook(paths: ProjectPaths, selector: str, name: str) -> Path:
    _validate(name)
    project = resolve(paths, selector)
    content: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": RESEARCH_KERNEL},
        "cells": [
            {
                "id": "objective",
                "cell_type": "markdown",
                "metadata": {},
                "source": f"# {name}\n\nDescribe your question and input data.",
            },
            {
                "id": "analysis",
                "cell_type": "code",
                "metadata": {},
                "execution_count": None,
                "outputs": [],
                "source": "",
            },
        ],
    }
    destination = project.directory / "notebooks" / f"{name}.ipynb"
    with ExitStack() as stack:
        fd = _checked(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=fd)
        folder = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, folder)
        _publish(folder, destination.name, json.dumps(content, indent=2) + "\n")
    return destination


def lab_command(paths: ProjectPaths, selector: str) -> tuple[Project, list[str]]:
    project = resolve(paths, selector)
    if find_spec("jupyterlab") is None:
        raise FinThesisError(
            "Run ./install.sh without --minimal or install the lab group to open JupyterLab."
        )
    with ExitStack() as stack:
        fd = _checked(stack, project)
        with suppress(FileNotFoundError):
            if not stat.S_ISDIR(os.stat("notebooks", dir_fd=fd, follow_symlinks=False).st_mode):
                raise FinThesisError("Expected a regular notebooks directory.")
    return project, [
        sys.executable,
        "-I",
        "-m",
        "jupyterlab",
        "--ServerApp.ip=127.0.0.1",
        "--ServerApp.root_dir=.",
    ]


# Shared directory and publication boundaries for notebook template generation.
read_project = _read
checked_directory = _checked
open_directory = _directory
publish_exclusive = _publish
