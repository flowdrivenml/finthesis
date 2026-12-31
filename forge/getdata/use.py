"""Which project uses which dataset, and which data may be deleted with one.

A project lists its datasets in its own folder. ``dataset.json`` says whether the
user keeps it, and repeats the projects, so that a deleted folder is noticed and
the registry can be rebuilt. Data is deleted only when nothing says otherwise.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from forge.datastore.store import Store
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

LISTED = ".datasets.json"
# Files in a project that can name a dataset.
_CODE = {".py", ".ipynb", ".toml", ".json", ".yaml", ".yml", ".sql", ".md", ".txt", ".r", ".jl"}
_LARGEST = 20 * 1024**2
_SKIPPED = {".git", ".venv", "venv", "node_modules", "__pycache__", "data"}


class Listed(BaseModel):
    datasets: list[str] = Field(default_factory=list[str])


@dataclass(frozen=True)
class Offered:
    """A dataset only this project uses."""

    name: str
    bytes: int


def listed(project: projects.Project) -> list[str]:
    try:
        return Listed.model_validate_json((project.directory / LISTED).read_bytes()).datasets
    except FileNotFoundError:
        return []
    except (OSError, ValidationError) as error:
        raise FinThesisError(f"The list of datasets of {project.name} cannot be read.") from error


def record(data: Store, project: projects.Project, name: str, kind: str = "raw") -> None:
    """Note in both places that the project uses the dataset."""
    names = listed(project)
    if name not in names:
        file = project.directory / LISTED
        temporary = file.with_suffix(".tmp")
        temporary.write_text(Listed(datasets=[*names, name]).model_dump_json(indent=2) + "\n")
        os.replace(temporary, file)
    data.mark(name, kind, project={"id": project.id, "name": project.name})


def keeps(extra: dict[str, object] | None) -> bool:
    """Everything is kept unless it was fetched for a project and nobody said Keep."""
    return (extra or {}).get("keep") is not False


def recorded(extra: dict[str, object] | None) -> list[dict[str, str]]:
    found = (extra or {}).get("projects")
    if not isinstance(found, list):
        return []
    return [p for p in found if isinstance(p, dict) and {"id", "name"} <= p.keys()]  # pyright: ignore


def inside(data: Store, data_root: Path, name: str, kind: str) -> bool:
    """Whether every file of every version is inside FinThesis's own data folder."""
    dataset = data.load(name, kind)
    root = data_root.resolve()
    return all(
        data.location(dataset, file).resolve().is_relative_to(root)
        for version in dataset.versions
        for file in version.files
    )


def twin(data: Store, name: str) -> bool:
    """Whether the Standard format of an original is here, under the same name."""
    if not (data.folder("canonical", name) / "dataset.json").is_file():
        return False
    if name.startswith("alpaca/"):
        return True
    made = data.load(name, "canonical").latest
    return all(isinstance((file.model_extra or {}).get("original"), str) for file in made.files)


def _code(folder: Path) -> Iterator[Path]:
    def fail(error: OSError) -> None:
        raise error

    for where, folders, files in os.walk(folder, onerror=fail):
        folders[:] = [f for f in folders if f not in _SKIPPED]
        for file in files:
            path = Path(where) / file
            if path.suffix.lower() in _CODE and file != LISTED:
                yield path


def _named(folder: Path, names: list[str]) -> set[str]:
    """The names that appear in any code under a folder."""
    found: set[str] = set()
    for path in _code(folder):
        if path.stat().st_size > _LARGEST:
            raise OSError(f"{path} is too large to search.")
        text = path.read_bytes()
        found.update(name for name in names if name.encode() in text)
    return found


def offered(
    paths: ProjectPaths,
    data: Store,
    project: projects.Project,
    busy: set[str] | None,
    elsewhere: tuple[Path, ...] = (),
) -> list[Offered]:
    """The datasets that may be deleted together with a project.

    All must be true: it is not kept; no other project lists it; its name is in no
    other project's code; its files are in FinThesis's data folder; nothing is
    downloading or using it. ``busy`` is None when that cannot be told.
    ``elsewhere`` are more folders of other projects' code.
    """
    if busy is None:
        return []
    try:
        found = projects.discover(paths)
        # A project that cannot be read might use anything.
        if found.issues:
            return []
        others = [p for p in found.projects if p.id != project.id]
        candidates: list[str] = []
        for name in listed(project):
            if not (data.folder("raw", name) / "dataset.json").is_file() or name in busy:
                continue
            kinds = ("raw", "canonical") if twin(data, name) else ("raw",)
            extras = [data.load(name, kind).model_extra for kind in kinds]
            if (
                not any(keeps(extra) for extra in extras)
                and all(p["id"] == project.id for extra in extras for p in recorded(extra))
                and all(inside(data, paths.data_root, name, kind) for kind in kinds)
            ):
                candidates.append(name)
        for other in others:
            if not candidates:
                return []
            used = set(listed(other))
            for folder in (other.directory, *elsewhere):
                used |= _named(folder, candidates)
            candidates = [name for name in candidates if name not in used]
        result: list[Offered] = []
        for name in candidates:
            both = [data.load(name, "raw")]
            if twin(data, name):
                both.append(data.load(name, "canonical"))
            sizes = {
                str(data.location(dataset, f)): f.bytes
                for dataset in both
                for v in dataset.versions
                for f in v.files
                if not (f.model_extra or {}).get("deleted")
            }
            result.append(Offered(name, sum(sizes.values())))
        return result
    except (OSError, FinThesisError, ValueError):
        return []
