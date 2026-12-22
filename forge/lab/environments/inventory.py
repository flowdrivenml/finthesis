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


CATEGORIES = {
    "FinThesis infrastructure": {"finthesis"},
    "Data processing": {"polars", "pandas", "pyarrow", "duckdb", "narwhals"},
    "Numerical computing": {"numpy", "scipy", "numba"},
    "Statistics": {"statsmodels", "arch", "pingouin"},
    "Machine learning": {"scikit-learn", "xgboost", "lightgbm", "catboost", "joblib"},
    "Deep learning": {"torch", "tensorflow", "jax", "keras"},
    "Optimization": {"optuna", "hyperopt", "optuna-integration", "optuna-dashboard"},
    "Visualization": {"matplotlib", "plotly", "altair", "seaborn"},
    "Storage and databases": {"sqlalchemy", "alembic", "redis"},
    "Networking": {"httpx", "requests", "aiohttp", "urllib3"},
    "Notebook infrastructure": {"jupyter", "jupyterlab", "ipykernel", "marimo", "nbformat", "nbconvert", "notebook"},
    "Development tools": {"ruff", "pytest", "black", "pyright", "mypy"},
}


def _categorize(name: str) -> str:
    norm = normalize(name)
    for cat, pkgs in CATEGORIES.items():
        if norm in pkgs or any(p == norm or p in norm for p in pkgs):
            return cat
    return "Other"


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
        direct: set[str] = {item.partition("==")[0] for item in lock.requested} if lock else set()
        if lock:
            folder = python.parent.parent / "lib" / ("python" + lock.python) / "site-packages"
            entries = distributions(path=[str(folder)])
        else:
            entries = distributions()
        raw_pkgs = []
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
                                for cand in [site_packages / tl, site_packages / f"{tl}.py", site_packages / f"{tl}.so"]:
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

            requirements = sorted(
                {
                    normalize(re.split(r"[^a-zA-Z0-9._-]", req.strip(), maxsplit=1)[0])
                    for req in dist.requires or ()
                    if req.strip() and "extra ==" not in req
                }
            )
            summary = dist.metadata.get("Summary")
            homepage = dist.metadata.get("Home-page") or dist.metadata.get("Project-URL")
            raw_pkgs.append({
                "name": dist.name,
                "version": dist.version,
                "size": pkg_size,
                "category": _categorize(dist.name),
                "summary": summary,
                "homepage": homepage,
                "dependencies": requirements,
                "direct": normalize(dist.name) in direct,
            })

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
            if is_direct:
                explanation = "Installed directly by you."
            elif environment == STANDARD:
                explanation = "Included in the protected research runtime."
            elif dependents:
                explanation = f"Required by {', '.join(dependents)}."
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
