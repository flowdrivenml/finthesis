"""Read installed distributions without importing notebook code."""

import sys
from functools import lru_cache
from importlib.metadata import distributions
from pathlib import Path
from typing import Any, cast

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from pydantic import BaseModel, Field, TypeAdapter

from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text

from .catalogue import category as _categorize
from .management import (
    all_managed,
    disk_size,
    managed_requirements,
    normalize,
    run_uv,
    source_checkout,
)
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
    size: int | None = Field(default=None, description="Installed size in bytes")
    category: str = "Other"
    summary: str | None = None
    homepage: str | None = None
    dependencies: list[str] = Field(default_factory=list[str])
    dependents: list[str] = Field(default_factory=list[str])
    direct: bool
    protected: bool = False
    managed_reason: str | None = None
    explanation: str = ""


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
        direct: set[str] = (
            {normalize(Requirement(item).name) for item in lock.requested} if lock else set()
        )
        managed_requirements_by_name = (
            {
                normalize(Requirement(value).name): value
                for value in managed_requirements(source_checkout(paths))
            }
            if lock
            else {}
        )
        managed: set[str] = set(managed_requirements_by_name) | {"finthesis"} if lock else set()
        python_version = (
            lock.python if lock else f"{sys.version_info.major}.{sys.version_info.minor}"
        )
        markers = cast(dict[str, str], default_environment())
        markers["python_version"] = python_version
        markers["python_full_version"] = python_version + ".0"
        markers["extra"] = ""
        if lock:
            folder = python.parent.parent / "lib" / ("python" + lock.python) / "site-packages"
            entries = distributions(path=[str(folder)])
        else:
            entries = distributions()

        raw_pkgs: list[dict[str, Any]] = []
        for dist in entries:
            path = getattr(dist, "_path", None)
            pkg_size: int | None = None
            if path:
                dist_info = Path(str(path))
                site_packages = dist_info.parent
                rec = dist.read_text("RECORD")
                total = 0
                if rec:
                    for line in rec.splitlines():
                        parts = line.split(",")
                        if parts:
                            try:
                                fp = site_packages / parts[0]
                                if fp.is_file():
                                    total += fp.stat().st_size
                            except Exception:
                                pass
                else:
                    try:
                        for p in dist_info.rglob("*"):
                            if p.is_file():
                                total += p.stat().st_size
                        top_level = dist.read_text("top_level.txt")
                        if top_level:
                            for tl in top_level.splitlines():
                                tl = tl.strip()
                                if not tl:
                                    continue
                                for cand in [
                                    site_packages / tl,
                                    site_packages / f"{tl}.py",
                                    site_packages / f"{tl}.so",
                                ]:
                                    if cand.is_file():
                                        total += cand.stat().st_size
                                    elif cand.is_dir():
                                        for p in cand.rglob("*"):
                                            if p.is_file():
                                                total += p.stat().st_size
                    except Exception:
                        pass
                if total > 0:
                    pkg_size = total

            requirements_set: set[str] = set()
            for raw_requirement in dist.requires or ():
                try:
                    requirement = Requirement(raw_requirement)
                except InvalidRequirement:
                    continue
                if requirement.marker and not requirement.marker.evaluate(markers):
                    continue
                requirements_set.add(normalize(requirement.name))
            requirements = sorted(requirements_set)

            summary = dist.metadata.get("Summary")
            normalized_name = normalize(dist.name)
            is_protected = environment == STANDARD or normalized_name in managed
            managed_reason = (
                "Standard FinThesis system environment."
                if environment == STANDARD
                else (
                    f"Required runtime dependency: {managed_requirements_by_name[normalized_name]}"
                    if normalized_name in managed_requirements_by_name
                    else None
                )
            )
            homepage = dist.metadata.get("Home-page") or dist.metadata.get("Project-URL")
            raw_pkgs.append(
                {
                    "name": dist.name,
                    "version": dist.version,
                    "size": pkg_size,
                    "category": _categorize(dist.name),
                    "summary": summary,
                    "homepage": homepage,
                    "dependencies": requirements,
                    "direct": normalize(dist.name) in direct,
                    "protected": is_protected,
                    "managed_reason": managed_reason,
                }
            )

        dep_map: dict[str, set[str]] = {}
        for p in raw_pkgs:
            p_norm = normalize(p["name"])
            for dep in p["dependencies"]:
                dep_map.setdefault(dep, set()).add(p["name"])

        packages: list[Package] = []
        for p in raw_pkgs:
            p_norm = normalize(p["name"])
            dependents = sorted(dep_map.get(p_norm, set()))
            is_direct = p["direct"]
            is_protected = p["protected"]
            managed_reason = p["managed_reason"]
            if is_protected:
                explanation = managed_reason or "FinThesis-managed dependency."
            elif is_direct:
                explanation = "Installed directly by you."
            elif dependents:
                explanation = "Required by " + ", ".join(dependents) + "."
            else:
                explanation = "Installed as an indirect dependency."

            packages.append(
                Package(
                    name=p["name"],
                    version=p["version"],
                    size=p["size"],
                    category=p["category"],
                    summary=p["summary"],
                    homepage=p["homepage"],
                    dependencies=p["dependencies"],
                    dependents=dependents,
                    direct=is_direct,
                    protected=is_protected,
                    managed_reason=managed_reason,
                    explanation=explanation,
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
            normalize(Requirement(item).name) for item in load(paths, environment).lock.requested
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
