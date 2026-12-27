"""Give an imported project its own environment, after the reader agrees.

Versions are never changed unasked, nothing is built unasked, and the project's
own files are never edited.
"""

import hashlib
import json
import re
import shutil
import tomllib
from collections.abc import Callable, Sequence
from contextlib import ExitStack, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, cast

from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from pydantic import BaseModel

from forge.lab import projects
from forge.lab.environments import management
from forge.lab.environments.selection import assign, associations, load
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths

from . import imported, needs

# Newest of the usual choices first; 3.14 still lacks some ready-made packages.
_ORDER = ("3.13", "3.12", "3.14")
_OFFLINE = re.compile(r"Cannot complete uv|error sending request|dns error|Failed to fetch", re.I)
_MISSING = re.compile(r"Because (?:all versions of )?([A-Za-z0-9_.-]+)[^ ]* (?:was|were) not found")
_NO_WHEEL = re.compile(
    r"Because (?:all versions of )?([A-Za-z0-9_.-]+)[^ ]* (?:has|have) no (?:usable )?wheels"
)

type Resolve = Callable[[Sequence[str], Sequence[str], str, bool, Sequence[str]], dict[str, str]]


class PackageNeed(BaseModel):
    name: str
    specifier: str
    source: str
    guess: bool
    status: Literal["install", "managed", "conflict", "failed", "unavailable"]
    version: str = ""
    note: str = ""
    # Whether it will be installed, and whether the reader may change that.
    selected: bool = True
    tickable: bool = True
    listed: bool = True  # false for a guess that is not on the checked list
    link: str = ""
    used: list[str] = []


class ImportReview(BaseModel):
    digest: str
    python: str
    packages: list[PackageNeed]
    total: int = 0
    warnings: list[str]
    # Why it cannot be installed as it stands; empty when it can.
    problem: str = ""
    # Packages with no ready-made build: installing runs their build code.
    build: list[str]
    newer_would_work: bool = False
    environment: str = ""
    trusted: bool = False


class ImportChoices(BaseModel):
    newest: bool = False
    build: bool = False
    # A notebook path, to install only what it needs.
    notebook: str = ""
    # The reader's ticks, by package name, over the suggested ones.
    ticked: dict[str, bool] = {}


def resolve(
    requirements: Sequence[str],
    constraints: Sequence[str],
    python: str,
    build: bool,
    binary_only: Sequence[str] = (),
) -> dict[str, str]:
    """Ask uv for exact versions without installing. Building runs package code."""
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        (folder / "requirements.in").write_text("\n".join(requirements) + "\n")
        (folder / "constraints.txt").write_text("\n".join(constraints) + "\n")
        only = ",".join(binary_only) if build else ":all:"
        output = management.run_uv(
            "pip",
            "compile",
            str(folder / "requirements.in"),
            "--constraint",
            str(folder / "constraints.txt"),
            "--python-version",
            python,
            "--no-header",
            "--no-annotate",
            *([f"--only-binary={only}"] if only else []),
        )
    pins = (line.partition("==") for line in output.splitlines() if "==" in line)
    return {canonicalize_name(n.strip()): v.split(";")[0].strip(" \\") for n, _, v in pins}


def _python(wanted: str, source: str, warnings: list[str]) -> str:
    if wanted:
        allowed = SpecifierSet(wanted)
        for version in _ORDER:
            if allowed.contains(version + ".0") or allowed.contains(version + ".99"):
                return version
        warnings.append(
            f"{source} asks for Python {wanted}. FinThesis offers 3.12 to 3.14, so 3.12 is "
            "used; old package versions may not install on it."
        )
        return "3.12"
    return _ORDER[0]


def _managed(paths: ProjectPaths) -> tuple[dict[str, str], tuple[str, ...]]:
    source = management.source_checkout(paths)
    locked = tomllib.loads((source / "uv.lock").read_text(encoding="utf-8"))
    versions = {
        str(canonicalize_name(str(p["name"]))): str(p.get("version", ""))
        for p in cast(list[dict[str, Any]], locked.get("package", []))
    }
    names = management.managed_names(source)
    return {n: versions.get(n, "") for n in names}, management.managed_requirements(source)


def review(
    paths: ProjectPaths,
    project: projects.Project,
    choices: ImportChoices,
    *,
    solve: Resolve = resolve,
) -> ImportReview:
    record = imported.record(project)
    if not record:
        raise FinThesisError("This project was not imported.")
    found = needs.detect(imported.files_root(project), choices.notebook)
    warnings = list(found.warnings)
    python = _python(found.python, found.python_source, warnings)
    managed, constraints = _managed(paths)
    packages = [_row(need, choices, managed) for need in found.needs]
    guessed = [p.name for p in packages if p.guess]

    def wanted(item: PackageNeed, newest: bool) -> str:
        return item.name + ("" if newest else item.specifier)

    accepted: list[PackageNeed] = []
    failed: dict[str, str] = {}
    pins: dict[str, str] = {}

    def add(group: list[PackageNeed]) -> None:
        """Keep everything that resolves together; halve a group to find what does not."""
        nonlocal pins
        try:
            pins = solve(
                [wanted(p, choices.newest) for p in (*accepted, *group)],
                constraints,
                python,
                choices.build,
                guessed,
            )
            accepted.extend(group)
        except FinThesisError as exc:
            reason = " ".join(str(exc).split())
            if _OFFLINE.search(reason):
                raise
            if len(group) == 1:
                failed[group[0].name] = reason
            else:
                add(group[: len(group) // 2])
                add(group[len(group) // 2 :])

    # Declared packages first, so that a guess gives way to them.
    unreachable = ""
    if todo := sorted((p for p in packages if p.selected and p.status == "install"), key=_order):
        try:
            add(todo)
        except FinThesisError as exc:
            # uv or the network is unavailable: no package is to blame.
            unreachable, failed = str(exc), {}

    built: list[str] = []
    newer = False
    for item in packages:
        reason = failed.get(item.name)
        if reason is None:
            if item.selected and item.status == "install":
                item.version = pins.get(canonicalize_name(item.name), "")
            continue
        item.status = "failed"
        missing, wheel = _MISSING.search(reason), _NO_WHEEL.search(reason)
        if missing and canonicalize_name(re.split("[=<>!~]", missing[1])[0]) == canonicalize_name(
            item.name
        ):
            item.status, item.note = "unavailable", "Not in the package index."
        elif wheel and not choices.build:
            item.note = f"No ready-made package for Python {python}."
            if item.guess:
                item.note += " FinThesis never builds a guess."
            else:
                built.append(re.split("[=<>!~]", wheel[1])[0])
                item.note += " Installing it builds it, which runs its code."
        else:
            item.note = "Does not work with the others: " + reason[-300:]
    if not choices.newest and (failed or any(p.status == "conflict" for p in packages)):
        with suppress(FinThesisError):
            solve(
                [wanted(p, True) for p in packages if p.selected and p.status != "unavailable"],
                constraints,
                python,
                False,
                (),
            )
            newer = True

    stopped = [p.name for p in packages if p.selected and p.status in {"conflict", "failed"}]
    problem = unreachable
    if stopped and not problem:
        problem = (
            f"{', '.join(stopped[:8])} cannot be installed as asked. You can install the rest."
        )
    if choices.newest:
        changed = [p.name for p in packages if p.selected and p.specifier]
        if changed:
            warnings.append("Newer versions than the project lists: " + ", ".join(changed) + ".")
    if any(p.guess and p.selected for p in packages):
        warnings.append("Some packages are guesses from the imports in the code.")
    if any(not p.listed for p in packages):
        warnings.append(
            "Some imports are not on FinThesis's checked list. A matching name does not make it "
            "the right package, so they are not ticked. Look at the package page first."
        )
    digest = hashlib.sha256(
        json.dumps(
            [
                python,
                choices.newest,
                choices.build,
                # Only what gets installed: a tick that changes nothing else keeps it.
                sorted(
                    f"{p.name}=={p.version}"
                    for p in packages
                    if p.selected and p.status == "install" and p.version
                ),
            ]
        ).encode()
    ).hexdigest()
    return ImportReview(
        digest=digest,
        python=python,
        packages=packages,
        total=len(pins),
        warnings=warnings,
        problem=problem,
        build=built,
        newer_would_work=newer,
        environment=record.environment,
        trusted=record.trusted,
    )


def _order(item: PackageNeed) -> int:
    return 2 if not item.listed else int(item.guess)


def _row(need: needs.Need, choices: ImportChoices, managed: dict[str, str]) -> PackageNeed:
    """One line of the review, with what is suggested for it."""
    listed = not need.guess or need.listed
    item = PackageNeed(
        name=need.name,
        specifier=need.specifier,
        source=need.source,
        guess=need.guess,
        listed=listed,
        link=f"https://pypi.org/project/{canonicalize_name(need.name)}/" if need.pip else "",
        used=need.used[:5],
        status="install" if need.pip else "unavailable",
        note=need.note,
        tickable=need.pip,
    )
    item.selected = need.pip and listed and not need.tool and not need.outside
    key = str(canonicalize_name(need.name))
    if need.pip and key in managed:
        # Already part of every environment, so there is nothing to tick.
        have = managed[key]
        item.listed, item.selected, item.tickable = True, True, False
        if not need.specifier or SpecifierSet(need.specifier).contains(have, prereleases=True):
            item.status, item.version = "managed", have
        elif choices.newest or choices.ticked.get(need.name) is False:
            item.status, item.version = "managed", have
            item.note = f"FinThesis's {have} is used instead of {need.specifier}."
        else:
            item.status, item.tickable = "conflict", True
            item.note = f"FinThesis's notebook tools use {have}; the project asks {need.specifier}."
        return item
    if need.tool:
        item.note = "A test or documentation tool."
    elif need.outside:
        item.note = "This notebook does not import it."
    if need.pip:
        item.selected = choices.ticked.get(need.name, item.selected)
    return item


def _environment_name(paths: ProjectPaths, project: projects.Project) -> str:
    base = (re.sub(r"[^A-Za-z0-9_-]", "-", project.name) or "imported")[:56]
    if base.lower() == "standard":
        base = "standard-project"
    taken = {e.name.casefold() for e in management.all_managed(paths)}
    name, number = base, 2
    while name.casefold() in taken:
        name, number = f"{base}-{number}", number + 1
    return name


def _discard(paths: ProjectPaths, environment: str) -> str:
    """Delete an environment only when nothing else uses it."""
    try:
        name = load(paths, environment).name
        management.delete(paths, environment, confirm=name)
    except FinThesisError as exc:
        return str(exc)
    return ""


def install(
    paths: ProjectPaths,
    project: projects.Project,
    choices: ImportChoices,
    digest: str,
    progress: management.Progress,
    *,
    solve: Resolve = resolve,
) -> str:
    """Build exactly what was reviewed in a new environment of this project's own."""
    progress("Checking the reviewed packages")
    plan = review(paths, project, choices, solve=solve)
    if plan.digest != digest:
        raise FinThesisError("The packages changed since you reviewed them. Review again.")
    if plan.problem:
        raise FinThesisError(plan.problem)
    pinned = [
        f"{p.name}=={p.version}"
        for p in plan.packages
        if p.selected and p.status == "install" and p.version
    ]
    installed = {p.name for p in plan.packages if p.status == "managed"} | {
        p.name for p in plan.packages if p.selected and p.status == "install"
    }
    left_out = {p.name: p.used for p in plan.packages if p.name not in installed and p.used}
    environment = management.create(
        paths,
        _environment_name(paths, project),
        python=plan.python,
        packages=pinned,
        progress=progress,
        allow_build=choices.build,
        binary_only=[p.name for p in plan.packages if p.guess],
    )
    previous = plan.environment
    with WorkspaceOwnership(paths):
        assign(paths, project, environment.id)
        imported.update_record(
            project,
            environment=environment.id,
            packages=imported.asked(project),
            left_out=left_out,
        )
    if previous and previous != environment.id:
        _discard(paths, previous)
    return environment.id


def trust(project: projects.Project) -> None:
    record = imported.record(project)
    if not record or not record.environment:
        raise FinThesisError("Install the project's environment first.")
    imported.update_record(project, trusted=True)


def delete(paths: ProjectPaths, project: projects.Project, confirm: str, environment: bool) -> str:
    """Delete an imported project. A folder used where it is stays untouched."""
    record = imported.record(project)
    if not record:
        raise FinThesisError("Only imported projects can be deleted here.")
    if confirm != project.name:
        raise FinThesisError("Confirm deletion with the exact project name.")
    with WorkspaceOwnership(paths), ExitStack() as stack:
        imported.busy(stack, project)
        used = {associations(project).environment, record.environment}
        shutil.rmtree(project.directory)
    if environment and record.environment in used and record.environment:
        kept = _discard(paths, record.environment)
        if kept:
            return "Project deleted. Its environment was kept: " + kept
    return "Project deleted."
