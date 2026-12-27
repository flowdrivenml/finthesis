"""Chosen notebook and project covers, kept beside a project. Notebook source is untouched.

A notebook entry written before the drawn covers is one word, a chart topic. It
is kept as that word, so the cover keeps its look until the user changes it.
"""

from collections.abc import Callable
from contextlib import suppress
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from forge.lab import editors, projects
from forge.lab.environments.selection import verified_path, write
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock

type Topic = Literal["gaps", "funding", "basis", "impact", "spread", "depth", "tape"]
TOPICS: tuple[str, ...] = get_args(Topic.__value__)
type Style = Literal["prints", "landscape", "tiles", "rings", "charts"]
type Colours = Literal[
    "mint",
    "blush",
    "sage",
    "mist",
    "pine",
    "stone",
    "harbour",
    "citrus",
    "rose",
    "forest",
    "slate",
    "dusk",
]
FILE = ".covers.json"


class CoverLook(BaseModel):
    """One cover as the user chose it. Anything left out follows the name."""

    model_config = ConfigDict(extra="forbid")
    style: Style
    art: str | None = Field(default=None, pattern=r"^[a-z]{2,24}$")
    colours: Colours | None = None
    # The text the picture is drawn from, kept so a rename does not change it.
    seed: str | None = Field(default=None, min_length=1, max_length=300)
    title: bool = False


class CoverStyle(BaseModel):
    """One style for the automatic covers of a whole project."""

    model_config = ConfigDict(extra="forbid")
    style: Style
    colours: Colours | None = None


class Covers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebooks: dict[str, Topic | CoverLook] = Field(default_factory=dict[str, Topic | CoverLook])
    # Left out of the file when unset, so it stays as it was before them.
    project: CoverLook | None = Field(default=None, exclude_if=lambda value: value is None)
    style: CoverStyle | None = Field(default=None, exclude_if=lambda value: value is None)


def _read(project: projects.Project) -> Covers:
    file = verified_path(project.directory / FILE)
    if not file.exists():
        return Covers()
    if not file.is_file() or file.stat().st_size > 1024**2:
        raise FinThesisError("The saved covers file is not a small regular file.")
    return Covers.model_validate_json(file.read_bytes())


def load(project: projects.Project) -> Covers:
    """A missing or unreadable file means every cover is automatic."""
    try:
        return _read(project)
    except (FinThesisError, OSError, ValueError):
        return Covers()


def _change(project: projects.Project, edit: Callable[[Covers], Covers]) -> None:
    """An unreadable file is left as it is, never replaced."""
    with acquire_file_lock(project.directory / ".covers.lock"):
        try:
            saved = _read(project)
        except ValueError as exc:
            raise FinThesisError(
                "The saved covers file can't be read, so it was left as it is."
            ) from exc
        changed = edit(saved)
        if changed != saved:
            write(project.directory / FILE, changed)


def _keep(project: projects.Project, notebook: str, look: Topic | CoverLook | None) -> None:
    def edit(saved: Covers) -> Covers:
        present = set(editors.notebooks(project))
        chosen = {n: c for n, c in saved.notebooks.items() if n in present}
        if look:
            chosen[notebook] = look
        else:
            chosen.pop(notebook, None)
        return saved.model_copy(update={"notebooks": chosen})

    _change(project, edit)


def assign(project: projects.Project, notebook: str, look: Topic | CoverLook | None) -> None:
    """Choose a notebook's cover, or pass nothing to return to the automatic one."""
    if notebook not in editors.notebooks(project):
        raise FinThesisError("Choose an existing notebook.")
    _keep(project, notebook, look)


def assign_project(project: projects.Project, look: CoverLook | None) -> None:
    """The project's own wide cover."""
    _change(project, lambda saved: saved.model_copy(update={"project": look}))


def assign_style(project: projects.Project, style: CoverStyle | None) -> None:
    """Covers chosen by hand are kept; this is for the automatic ones."""
    _change(project, lambda saved: saved.model_copy(update={"style": style}))


def carry(
    project: projects.Project,
    file: str,
    destination: projects.Project,
    output: str | None,
    *,
    keep: bool,
) -> None:
    """Follow a notebook through a change. A cover must never fail that change."""
    with suppress(FinThesisError, OSError):
        look = load(project).notebooks.get(file)
        if output:
            _keep(destination, output, look)
        if not keep:
            _keep(project, file, None)
