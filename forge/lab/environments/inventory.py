"""Read installed distributions without importing notebook code."""

import re
import sys
from functools import lru_cache
from importlib.metadata import distributions
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter

from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text

from .management import all_managed, disk_size, normalize, run_uv
from .selection import STANDARD, Lock, associations, interpreter, lease, load


class EnvironmentSummary(BaseModel):
    id: str
    name: str
    python: str
    count: int
    modified: int
    size: int
    available: bool = True
    projects: list[str] = Field(default_factory=list[str])
    overrides: list[str] = Field(default_factory=list[str])
    active: list[str] = Field(default_factory=list[str])


class Package(BaseModel):
    name: str
    version: str
    dependencies: list[str]
    direct: bool


class EnvironmentDetails(BaseModel):
    packages: list[Package]
    notebooks: list[str]
    lock: Lock | None
    problem: str | None


class Update(BaseModel):
    name: str
    latest_version: str


@lru_cache(maxsize=1)
def _standard() -> EnvironmentSummary:
    prefix = Path(sys.prefix)
    return EnvironmentSummary(
        id=STANDARD,
        name="Standard research",
        python=f"{sys.version_info.major}.{sys.version_info.minor}",
        count=sum(1 for _ in distributions()),
        size=disk_size(prefix) if (prefix / "pyvenv.cfg").is_file() else 0,
        modified=int(prefix.stat().st_mtime),
    )


def inventory(paths: ProjectPaths) -> list[EnvironmentSummary]:
    """List protected and managed interpreters with portable project assignments."""
    items = [_standard().model_copy(deep=True)]
    for env in all_managed(paths):
        try:
            interpreter(paths, env.id)
            available = True
        except FinThesisError:
            available = False
        items.append(
            EnvironmentSummary(
                id=env.id,
                name=env.name,
                python=env.lock.python,
                count=len(env.lock.packages) + 1,
                size=env.size,
                modified=env.modified,
                available=available,
            )
        )
    by_id = {e.id: e for e in items}
    for project in projects.discover(paths).projects:
        try:
            settings = associations(project)
        except (FinThesisError, OSError):
            continue
        if settings.environment in by_id:
            by_id[settings.environment].projects.append(project.name)
        for file, key in settings.notebooks.items():
            if key in by_id:
                by_id[key].overrides.append(f"{project.name}/{file}")
    return sorted(items, key=lambda env: (env.id != STANDARD, env.name.casefold()))


def details(paths: ProjectPaths, environment: str) -> EnvironmentDetails:
    with lease(paths, environment) as (python, _):
        lock = load(paths, environment).lock if environment != STANDARD else None
        direct: set[str] = {item.partition("==")[0] for item in lock.requested} if lock else set()
        if lock:
            folder = python.parent.parent / "lib" / ("python" + lock.python) / "site-packages"
            entries = distributions(path=[str(folder)])
        else:
            entries = distributions()
        packages: list[Package] = []
        for dist in entries:
            requirements = sorted(
                {
                    normalize(re.split(r"[^a-zA-Z0-9._-]", req.strip(), maxsplit=1)[0])
                    for req in dist.requires or ()
                    if req.strip() and "extra ==" not in req
                }
            )
            packages.append(
                Package(
                    name=dist.name,
                    version=dist.version,
                    dependencies=requirements,
                    direct=normalize(dist.name) in direct,
                )
            )
        notes: list[str] = []
        for project in projects.discover(paths).projects:
            try:
                settings = associations(project)
                notes.extend(
                    f"{project.name}/{note}"
                    for note in editors.notebooks(project)
                    if settings.notebooks.get(note, settings.environment) == environment
                )
            except (FinThesisError, OSError):
                continue
        problem = None
        try:
            run_uv("pip", "check", "--python", str(python), offline=True)
        except FinThesisError as exc:
            problem = safe_text(str(exc))
        if lock and sorted(lock.packages) != sorted(
            f"{normalize(pkg.name)}=={pkg.version}"
            for pkg in packages
            if normalize(pkg.name) != "finthesis"
        ):
            problem = (problem or "") + " Installed packages differ from the managed lock."
    return EnvironmentDetails(
        packages=sorted(packages, key=lambda p: (not p.direct, p.name.lower())),
        notebooks=notes,
        lock=lock,
        problem=problem,
    )


def updates(paths: ProjectPaths, environment: str) -> list[Update]:
    with lease(paths, environment) as (python, _):
        direct: set[str] = {
            item.partition("==")[0] for item in load(paths, environment).lock.requested
        }
        if not direct:
            return []
        # Do not query the index for the locked toolchain. Only the user's
        # explicitly added packages can be upgraded from this view.
        installed = run_uv("pip", "list", "--python", str(python), "--format", "freeze")
        exclusions: list[str] = []
        for line in installed.splitlines():
            package = normalize(line.partition("==")[0])
            if package not in direct:
                exclusions.extend(("--exclude", package))
        listing = run_uv(
            "pip", "list", "--python", str(python), "--outdated", "--format", "json", *exclusions
        )
        return [
            update
            for update in TypeAdapter(list[Update]).validate_json(listing)
            if normalize(update.name) in direct
        ]
