"""Chosen notebook illustrations, kept beside a project. Notebook source is untouched."""

from contextlib import suppress
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from forge.lab import editors, projects
from forge.lab.environments.selection import verified_path, write
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock

type Topic = Literal["gaps", "funding", "basis", "impact", "spread", "depth", "tape"]
TOPICS: tuple[str, ...] = get_args(Topic.__value__)
FILE = ".covers.json"


class Covers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebooks: dict[str, Topic] = Field(default_factory=dict[str, Topic])


def load(project: projects.Project) -> dict[str, Topic]:
    """A missing or unreadable file means every cover is automatic."""
    try:
        file = verified_path(project.directory / FILE)
        if not file.is_file() or file.stat().st_size > 1024**2:
            return {}
        return Covers.model_validate_json(file.read_bytes()).notebooks
    except (FinThesisError, OSError, ValueError):
        return {}


def _save(project: projects.Project, notebook: str, topic: Topic | None) -> None:
    with acquire_file_lock(project.directory / ".covers.lock"):
        saved = load(project)
        present = set(editors.notebooks(project))
        chosen: dict[str, Topic] = {n: t for n, t in saved.items() if n in present}
        if topic:
            chosen[notebook] = topic
        else:
            chosen.pop(notebook, None)
        if chosen != saved:
            write(project.directory / FILE, Covers(notebooks=chosen))


def assign(project: projects.Project, notebook: str, topic: Topic | None) -> None:
    """Choose a cover, or pass no topic to return to the automatic one."""
    if notebook not in editors.notebooks(project):
        raise FinThesisError("Choose an existing notebook.")
    _save(project, notebook, topic)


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
        topic = load(project).get(file)
        if output:
            _save(destination, output, topic)
        if not keep:
            _save(project, file, None)
