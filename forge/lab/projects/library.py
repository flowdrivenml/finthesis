"""Display metadata and environment compatibility for notebook templates."""

import re
from functools import lru_cache
from importlib.metadata import PathDistribution, distributions
from typing import Literal

from packaging.requirements import InvalidRequirement, Requirement
from pydantic import BaseModel

from forge.lab.environments.management import managed_requirements, normalize, source_checkout
from forge.lab.environments.selection import STANDARD, lease, load
from forge.lab.projects import preview
from forge.lab.projects.templates import Notebook
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

# title, category, description. Descriptions state only what each notebook does.
_MARIMO = {
    "blank": (
        "Blank notebook",
        "getting-started",
        "A marimo notebook with your research inputs connected and nothing else written yet.",
    ),
    "exploration": (
        "Explore dataset",
        "exploration",
        "Show the selected stream's membership and its first 25 rows with Polars.",
    ),
    "optimize": (
        "Optimize and track",
        "optimization",
        "Trial count and run controls around an objective you write yourself. Study execution is left for you to add.",
    ),
    "dataset-inspection": (
        "Dataset inspection",
        "exploration",
        "Inspect a publication's streams, partitions and lineage with a bounded sample.",
    ),
    "pipeline": (
        "Historical data pipeline",
        "getting-started",
        "Review a saved pipeline recipe and its plan before any data is downloaded.",
    ),
    "cross-exchange": (
        "Cross-exchange research",
        "microstructure",
        "Compare sampled trade prices across venues, base and quote assets.",
    ),
    "trades": (
        "Trade analysis",
        "microstructure",
        "Compare side, price, base size and frequency within each trade stream.",
    ),
    "depth": (
        "Order book inspection",
        "microstructure",
        "Inspect book levels and replay compatible snapshots and absolute updates.",
    ),
    "quality": (
        "Data quality and integrity",
        "integrity",
        "Check observed clock availability. Time bounds do not prove continuous coverage.",
    ),
    "distribution": (
        "Event distribution",
        "statistics",
        "See how sampled events are distributed across UTC seconds.",
    ),
    "multi-instrument": (
        "Multi-instrument research",
        "microstructure",
        "Compare sampled event counts across the streams you select.",
    ),
    "parameterized": (
        "Parameterized experiment",
        "statistics",
        "Vary the time bucket width and see how sampled counts change.",
    ),
    "studies": (
        "Study comparison",
        "optimization",
        "Compare completed trials within one inactive study and a single objective.",
    ),
}
_JUPYTER = {
    "blank": (
        "Blank notebook",
        "getting-started",
        "One empty code cell on the FinThesis Research kernel.",
    ),
    "exploration": (
        "Explore dataset",
        "exploration",
        "A heading and an empty code cell. Created from a dataset, it reopens the inputs and samples rows.",
    ),
    "optimize": (
        "Optimize and track",
        "optimization",
        "An objective stub you must implement before running a managed Optuna study.",
    ),
}
_ORDER = list(_MARIMO)
CATEGORIES = (
    "getting-started",
    "exploration",
    "integrity",
    "microstructure",
    "statistics",
    "optimization",
    "machine-learning",
    "custom",
)
# Import names whose distribution is named differently.
_DISTRIBUTIONS = {
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "yaml": "PyYAML",
    "PIL": "Pillow",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "forge": "finthesis",
    "skopt": "scikit-optimize",
    "Bio": "biopython",
    "attr": "attrs",
    "IPython": "ipython",
}

type DependencyStatus = Literal["compatible", "missing", "incompatible", "managed", "unknown"]


class Summary(BaseModel):
    title: str
    description: str
    category: str
    cells: int
    order: int
    packages: list[str]


class Dependency(BaseModel):
    name: str
    module: str = ""
    required: str = ""
    installed: str = ""
    status: DependencyStatus
    origin: Literal["declared", "detected", "optional", "local"]
    note: str = ""


class Compatibility(BaseModel):
    environment: str
    name: str
    python: str
    packages: int
    dependencies: list[Dependency]


def body(item: Notebook, rendered: bytes) -> bytes:
    return rendered if item.location == "builtin/marimo" else item.source


@lru_cache(maxsize=256)
def _parsed(source: bytes, editor: str) -> preview.NotebookPreview:
    return preview.parse(source, "marimo" if editor == "marimo" else "jupyter")


def parsed(source: bytes, editor: str) -> preview.NotebookPreview:
    """Cached by exact content, so edits and replacements can never serve stale cells."""
    return _parsed(source, editor).model_copy(deep=True)


def _readable(name: str) -> str:
    return re.sub(r"[-_]+", " ", name).strip().capitalize()


def declared(item: Notebook) -> list[str]:
    return list(item.descriptor.dependencies.python)


def summarize(item: Notebook, editor: str, rendered: bytes) -> Summary:
    name = item.descriptor.template.name
    notebook = _parsed(body(item, rendered), editor)
    known = (_MARIMO if editor == "marimo" else _JUPYTER).get(name)
    described = item.descriptor.template.description
    if item.scope == "builtin" and known:
        title, category, description = known
        order = _ORDER.index(name)
    else:
        # A file without a descriptor has no chosen name, so prefer its own heading.
        plain = not item.location.endswith(("files/source.py", "files/source.ipynb"))
        title = (preview.heading(notebook.cells) if plain else "") or (
            _readable(name) if plain else name
        )
        description = described or preview.summary(notebook.cells)
        category = item.descriptor.template.topic or "custom"
        order = len(_ORDER)
    return Summary(
        title=title,
        description=description,
        category=category if category in CATEGORIES else "custom",
        cells=notebook.total_cells,
        order=order,
        packages=declared(item),
    )


def _installed(paths: ProjectPaths, environment: str) -> tuple[dict[str, str], dict[str, str], str]:
    """Versions and import owners of one environment, read from metadata only."""
    with lease(paths, environment) as (python, _):
        if environment == STANDARD:
            import sys

            entries = distributions()
            version = f"{sys.version_info.major}.{sys.version_info.minor}"
        else:
            version = load(paths, environment).lock.python
            folder = python.parent.parent / "lib" / ("python" + version) / "site-packages"
            entries = distributions(path=[str(folder)])
        versions: dict[str, str] = {}
        owners: dict[str, str] = {}
        for dist in entries:
            label = dist.metadata["Name"]
            if not label:
                continue
            key = normalize(label)
            versions.setdefault(key, dist.version)
            top = dist.read_text("top_level.txt") if isinstance(dist, PathDistribution) else None
            for module in (top or "").split():
                owners.setdefault(module, key)
        return versions, owners, version


def _declared_requirement(value: str) -> Requirement | None:
    try:
        return Requirement(value)
    except InvalidRequirement:
        return None


def compatibility(
    paths: ProjectPaths, item: Notebook, editor: str, rendered: bytes, environment: str
) -> Compatibility:
    notebook = _parsed(body(item, rendered), editor)
    versions, owners, python = _installed(paths, environment)
    managed: set[str] = set()
    title = "Standard research"
    if environment != STANDARD:
        title = load(paths, environment).name
        try:
            managed = {
                normalize(Requirement(value).name)
                for value in managed_requirements(source_checkout(paths))
            }
        except (FinThesisError, InvalidRequirement, OSError):
            managed = set()
    managed.add("finthesis")

    def distribution(module: str) -> tuple[str, bool]:
        if module in _DISTRIBUTIONS:
            return _DISTRIBUTIONS[module], True
        if module in owners:
            return owners[module], True
        return module, normalize(module) in versions

    rows: dict[str, Dependency] = {}

    def add(
        name: str,
        origin: str,
        *,
        module: str = "",
        required: str = "",
        sure: bool = True,
        note: str = "",
    ) -> None:
        key = normalize(name)
        if key in rows:
            rows[key].module = rows[key].module or module
            return
        installed = versions.get(key, "")
        status: DependencyStatus
        if (
            installed
            and required
            and not Requirement(f"{name}{required}").specifier.contains(installed, prereleases=True)
        ):
            status = "incompatible"
        elif installed:
            status = "managed" if key in managed else "compatible"
        elif sure:
            status = "missing"
        else:
            status = "unknown"
            note = note or "No installed package provides this import. Its package name is unknown."
        rows[key] = Dependency(
            name=name,
            module=module,
            required=required,
            installed=installed,
            status=status,
            origin=origin,  # type: ignore[arg-type]
            note=note,
        )

    for value in declared(item):
        requirement = _declared_requirement(value)
        if requirement is None:
            rows[value] = Dependency(name=value, status="unknown", origin="declared")
            continue
        # Published templates record import names, built-ins record package names.
        name, _ = distribution(requirement.name)
        add(name, "declared", required=str(requirement.specifier))
    local: set[str] = set()
    for found in preview.imports(notebook.cells):
        module = found.module
        if (paths.root / "research" / module).is_dir() or (
            paths.root / "research" / f"{module}.py"
        ).is_file():
            local.add(module)
            continue
        name, sure = distribution(module)
        add(name, "optional" if found.optional else "detected", module=module, sure=sure)
    for module in sorted(local):
        rows[module] = Dependency(
            name=module, module=module, status="unknown", origin="local", note="Local project code."
        )
    order = {"incompatible": 0, "missing": 1, "unknown": 2, "compatible": 3, "managed": 4}
    return Compatibility(
        environment=environment,
        name=title,
        python=python,
        packages=len(versions),
        dependencies=sorted(rows.values(), key=lambda r: (order[r.status], r.name.casefold())),
    )
