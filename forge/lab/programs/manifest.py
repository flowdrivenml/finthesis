"""``finthesis.toml`` and where programs are. Reading it never builds or runs anything.

A program is a folder of a research project. Its id is that folder's path inside
the project, such as ``code/momentum-fast``. ``source/...`` is an imported
project's own files, wherever they are kept.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from forge.lab import projects
from forge.lab.projects import imported
from forge.shared.errors import FinThesisError

FILE = "finthesis.toml"
type Language = Literal["rust", "sql", "python", "other"]
NAMES: dict[str, str] = {
    "rust": "Rust",
    "sql": "SQL",
    "python": "Python",
    "other": "Your own command",
}
_SKIPPED = {"target", "node_modules", "__pycache__", "data", "out", "build", "venv"}
_DEPTH = 4
_MOST = 100
_LARGEST = 64 * 1024
ALIAS = re.compile(r"[a-z_][a-z0-9_]{0,62}")


class Compare(BaseModel):
    """How this program's result is compared: what the person chose last."""

    model_config = ConfigDict(extra="forbid")

    keys: list[str] = []
    tolerance: float | None = Field(default=None, ge=0)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    name: str = Field(min_length=1, max_length=80)
    language: Language
    about: str = Field(default="", max_length=300)
    build: list[str] = []
    run: list[str] = []
    query: str = ""
    # Short name in the program, and the dataset's id.
    data: dict[str, str] = {}
    compare: Compare | None = None

    @model_validator(mode="after")
    def complete(self) -> Manifest:
        if self.language == "sql":
            if not self.query or self.build or self.run:
                raise ValueError("an SQL program has a query, and no build or run")
            if Path(self.query).is_absolute() or ".." in Path(self.query).parts:
                raise ValueError("the query is a file inside the program's folder")
        elif not self.run or not self.run[0] or self.query:
            raise ValueError("a program needs a run command")
        if self.build and not self.build[0]:
            raise ValueError("the build command starts with a program")
        if any("\0" in word for word in [*self.build, *self.run]):
            raise ValueError("a command cannot hold a zero byte")
        if any(not ALIAS.fullmatch(alias) for alias in self.data):
            raise ValueError("data names use lower case letters, digits and _")
        return self


@dataclass(frozen=True)
class Program:
    id: str
    folder: Path
    manifest: Manifest | None
    # Why the file cannot be used.
    problem: str = ""

    @property
    def name(self) -> str:
        return self.manifest.name if self.manifest else self.folder.name


@dataclass(frozen=True)
class Offer:
    """A folder that looks like a program, but has no finthesis.toml."""

    id: str
    folder: Path
    language: Language
    query: str = ""


def parse(text: str) -> Manifest:
    try:
        return Manifest.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as error:
        raise FinThesisError(f"{FILE} is not valid TOML: {error}") from error
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        what = first["msg"].removeprefix("Value error, ")
        raise FinThesisError(f"{FILE}: {where + ': ' if where else ''}{what}.") from error


def _value(value: str | list[str]) -> str:
    # A JSON string or list of strings is also valid TOML, apart from DEL.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def render(manifest: Manifest) -> str:
    lines = ["version = 1", f"name = {_value(manifest.name)}"]
    lines.append(f"language = {_value(manifest.language)}")
    for key in ("about", "build", "run", "query"):
        if value := getattr(manifest, key):
            lines.append(f"{key} = {_value(value)}")
    if manifest.data:
        lines += ["", "# The data, by its id in FinThesis.", "[data]"]
        lines += [f"{alias} = {_value(name)}" for alias, name in manifest.data.items()]
    return "\n".join(lines) + "\n"


def read(folder: Path) -> Manifest:
    file = folder / FILE
    if file.is_symlink() or not file.is_file() or file.stat().st_size > _LARGEST:
        raise FinThesisError(f"{FILE} must be a small, regular file.")
    return parse(file.read_text(encoding="utf-8"))


def roots(project: projects.Project) -> list[tuple[str, Path]]:
    """The folders that can hold programs, with the start of their ids."""
    found = [("", project.directory)]
    item = imported.record(project)
    if item and item.folder:
        folder = Path(item.folder)
        if folder.is_dir() and not folder.is_symlink():
            found.append(("source", folder))
    return found


def folder_of(project: projects.Project, identity: str) -> Path:
    """The folder of a program id, refusing anything that leaves the project."""
    parts = identity.split("/")
    if not identity or any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        raise FinThesisError("That folder is not in the project.")
    base, rest = project.directory, parts
    if parts[0] == "source" and len(roots(project)) > 1:
        base, rest = roots(project)[1][1], parts[1:]
    folder = base.joinpath(*rest)
    if folder.resolve() != base.resolve().joinpath(*rest) or not folder.is_dir():
        raise FinThesisError("That folder is not in the project, or goes through a link.")
    return folder


def identity_of(project: projects.Project, folder: Path) -> str | None:
    folder = folder.resolve()
    for start, root in reversed(roots(project)):
        if folder.is_relative_to(root.resolve()):
            relative = folder.relative_to(root.resolve()).as_posix()
            relative = "" if relative == "." else relative
            return "/".join(part for part in (start, relative) if part) or None
    return None


def _cargo_package(folder: Path) -> bool:
    try:
        file = folder / "Cargo.toml"
        if file.is_symlink() or not file.is_file() or file.stat().st_size > _LARGEST:
            return False
        return "package" in tomllib.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False


def discover(project: projects.Project) -> tuple[list[Program], list[Offer]]:
    programs: list[Program] = []
    offers: list[Offer] = []
    seen = 0
    for start, root in roots(project):
        for where, folders, files in os.walk(root):
            folder = Path(where)
            depth = len(folder.relative_to(root).parts)
            seen += 1
            if seen > 5000 or len(programs) >= _MOST:
                return programs, offers
            folders[:] = sorted(
                name
                for name in folders
                if depth < _DEPTH
                and not name.startswith(".")
                and name not in _SKIPPED
                and not (folder / name).is_symlink()
            )
            if (depth == 0 and not start) or (start == "" and folder == root / "notebooks"):
                if folder != root:
                    folders[:] = []
                continue
            identity = "/".join(p for p in (start, folder.relative_to(root).as_posix()) if p != ".")
            identity = identity.strip("/")
            if FILE in files:
                try:
                    programs.append(Program(identity, folder, read(folder)))
                except (FinThesisError, OSError, UnicodeError) as error:
                    programs.append(Program(identity, folder, None, str(error)))
                folders[:] = []
            elif _cargo_package(folder):
                offers.append(Offer(identity, folder, "rust"))
                folders[:] = []
            elif queries := sorted(f for f in files if f.lower().endswith(".sql")):
                offers.append(Offer(identity, folder, "sql", queries[0]))
    return programs, offers[:20]


def find(project: projects.Project, identity: str) -> Program:
    folder = folder_of(project, identity)
    try:
        return Program(identity, folder, read(folder))
    except FileNotFoundError:
        raise FinThesisError(f"There is no {FILE} in {identity}.") from None
