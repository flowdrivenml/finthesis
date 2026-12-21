"""Portable project notebook associations and owned interpreter leases."""

import fcntl
import os
import re
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths

STANDARD = "standard"
ASSOCIATIONS = ".environments.json"
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


class Lock(BaseModel):
    """Pinned Python distribution set for this FinThesis checkout."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    python: str = Field(pattern=r"^3\.1[234]$")
    packages: tuple[str, ...] = Field(max_length=1024)
    requested: tuple[str, ...] = Field(max_length=256)


class Environment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    revision: str
    modified: int
    size: int
    lock: Lock


class Associations(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: str = STANDARD
    notebooks: dict[str, str] = Field(default_factory=dict[str, str])


def verified_path(path: Path) -> Path:
    if path.is_symlink() or path.resolve() != path:
        raise FinThesisError("Linked environment paths are unsupported.")
    return path


def root(paths: ProjectPaths) -> Path:
    return verified_path(paths.root / ".install" / "research-envs")


def write(path: Path, model: BaseModel) -> None:
    verified_path(path)
    temp = path.with_name(f".{uuid4()}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as file:
            file.write(model.model_dump_json(indent=2) + "\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def associations(project: projects.Project) -> Associations:
    projects.configuration(project)
    file = verified_path(project.directory / ASSOCIATIONS)
    if not file.exists():
        return Associations()
    if not file.is_file() or file.stat().st_size > 1024**2:
        raise FinThesisError("Check the project's environment assignments.")
    try:
        return Associations.model_validate_json(file.read_bytes())
    except ValueError as exc:
        raise FinThesisError("Invalid project environment assignments.") from exc


def selected(project: projects.Project, notebook: str | None = None) -> str:
    """Resolve the project default or the exact notebook override, without fallback."""
    settings = associations(project)
    return settings.notebooks.get(notebook or "", settings.environment)


def override(project: projects.Project, notebook: str) -> str:
    return associations(project).notebooks.get(notebook, "")


def _id(value: str) -> str:
    if not UUID.fullmatch(value):
        raise FinThesisError("Choose a managed research environment.")
    return value


def load(paths: ProjectPaths, environment: str) -> Environment:
    file = verified_path(root(paths) / (_id(environment) + ".json"))
    if not file.is_file() or file.stat().st_size > 1024**2:
        raise FinThesisError(
            "Research environment unavailable. Recreate it or change the selection."
        )
    try:
        env = Environment.model_validate_json(file.read_bytes())
    except ValueError as exc:
        raise FinThesisError("Invalid research environment descriptor.") from exc
    if env.id != environment:
        raise FinThesisError("Research environment identity mismatch.")
    _id(env.revision)
    return env


def directory(paths: ProjectPaths, env: Environment) -> Path:
    return verified_path(root(paths) / _id(env.id) / _id(env.revision))


def name(paths: ProjectPaths, environment: str) -> str:
    if environment == STANDARD:
        return "Standard research"
    return load(paths, environment).name


def interpreter(paths: ProjectPaths, environment: str) -> Path:
    if environment == STANDARD:
        return Path(sys.executable)
    env = load(paths, environment)
    folder = directory(paths, env)
    binary = verified_path(folder / "bin") / "python"
    if (
        not verified_path(folder / "pyvenv.cfg").is_file()
        or not binary.is_file()
        or not os.access(binary, os.X_OK)
    ):
        raise FinThesisError(
            "Selected Python installation is incomplete. Recreate the environment."
        )
    return binary


@contextmanager
def locked(paths: ProjectPaths, environment: str, *, shared: bool = False) -> Generator[int]:
    path = root(paths) / (_id(environment) + ".lock")
    fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        try:
            fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise FinThesisError(
                "Environment in use. Save work, stop its sessions or wait for package changes."
            ) from exc
        yield fd
    finally:
        os.close(fd)


@contextmanager
def lease(paths: ProjectPaths, environment: str) -> Generator[tuple[Path, int | None]]:
    """Keep package operations out until all interpreter owners have closed the fd."""
    if environment == STANDARD:
        yield interpreter(paths, environment), None
    else:
        load(paths, environment)
        with locked(paths, environment, shared=True) as fd:
            yield interpreter(paths, environment), fd


def assign(
    paths: ProjectPaths, project: projects.Project, environment: str, notebook: str | None = None
) -> None:
    """Assign a stable identity. An empty notebook override restores inheritance."""
    if projects.resolve(paths, project.id) != project:
        raise FinThesisError("Research project changed during assignment.")
    with acquire_file_lock(project.directory / ".environments.lock"):
        config = associations(project)
        if notebook is not None:
            if notebook not in editors.notebooks(project):
                raise FinThesisError("Choose an existing notebook.")
            if environment:
                config.notebooks[notebook] = environment
            else:
                config.notebooks.pop(notebook, None)
        else:
            config.environment = environment
        with lease(paths, environment or config.environment):
            write(project.directory / ASSOCIATIONS, config)


def forget(project: projects.Project, notebook: str) -> None:
    """Clear the previous association after a notebook is removed or moved."""
    with acquire_file_lock(project.directory / ".environments.lock"):
        config = associations(project)
        if config.notebooks.pop(notebook, None):
            write(project.directory / ASSOCIATIONS, config)
