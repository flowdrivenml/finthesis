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

from forge.lab import editors, projects
from forge.lab.environments import management
from forge.lab.environments.selection import assign, associations, load
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths

from . import imported, needs

# Newest of the usual choices first; 3.14 still lacks some ready-made packages.
_ORDER = ("3.13", "3.12", "3.14")
_MISSING = re.compile(r"Because (?:all versions of )?([A-Za-z0-9_.-]+)[^ ]* (?:was|were) not found")
_NO_WHEEL = re.compile(
    r"Because (?:all versions of )?([A-Za-z0-9_.-]+)[^ ]* (?:has|have) no (?:usable )?wheels"
)

type Resolve = Callable[[Sequence[str], Sequence[str], str, bool], dict[str, str]]


class PackageNeed(BaseModel):
    name: str
    specifier: str
    source: str
    guess: bool
    status: Literal["install", "managed", "conflict", "unavailable"]
    version: str = ""
    note: str = ""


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


def resolve(
    requirements: Sequence[str], constraints: Sequence[str], python: str, build: bool
) -> dict[str, str]:
    """Ask uv for exact versions without installing. Building runs package code."""
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        (folder / "requirements.in").write_text("\n".join(requirements) + "\n")
        (folder / "constraints.txt").write_text("\n".join(constraints) + "\n")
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
            *([] if build else ["--only-binary=:all:"]),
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
    found = needs.detect(imported.files_root(project))
    warnings = list(found.warnings)
    python = _python(found.python, found.python_source, warnings)
    managed, constraints = _managed(paths)
    packages: list[PackageNeed] = []
    conflicts: list[str] = []
    for need in found.needs:
        item = PackageNeed(
            name=need.name,
            specifier=need.specifier,
            source=need.source,
            guess=need.guess,
            status="install" if need.pip else "unavailable",
            note=need.note,
        )
        key = str(canonicalize_name(need.name))
        if need.pip and key in managed:
            have = managed[key]
            if not need.specifier or SpecifierSet(need.specifier).contains(have, prereleases=True):
                item.status, item.version = "managed", have
            elif choices.newest:
                item.status, item.version = "managed", have
                item.note = f"FinThesis's {have} is used instead of {need.specifier}."
            else:
                item.status = "conflict"
                item.note = (
                    f"FinThesis's notebook tools use {have}; the project asks {need.specifier}."
                )
                conflicts.append(need.name)
        packages.append(item)

    built: list[str] = []
    problem, newer, pins = "", False, dict[str, str]()

    def wanted(newest: bool) -> list[str]:
        return [p.name + ("" if newest else p.specifier) for p in packages if p.status == "install"]

    for _ in range(12):
        if not wanted(choices.newest):
            break
        try:
            pins = solve(wanted(choices.newest), constraints, python, choices.build)
            break
        except FinThesisError as exc:
            reason = " ".join(str(exc).split())
            missing = _MISSING.search(reason)
            wheel = _NO_WHEEL.search(reason)
            if missing:
                name = canonicalize_name(missing[1].split("=")[0].split("<")[0].split(">")[0])
                gone = [p for p in packages if canonicalize_name(p.name) == name]
                if gone and gone[0].status == "install":
                    gone[0].status = "unavailable"
                    gone[0].note = "Not in the package index."
                    continue
            if not choices.newest:
                with suppress(FinThesisError):
                    solve(wanted(True), constraints, python, False)
                    newer = True
            if wheel and not choices.build:
                built.append(re.split("[=<>!~]", wheel[1])[0])
                problem = (
                    f"{built[0]} has no ready-made package for Python {python}. Installing it "
                    "builds it, which runs its code on this computer."
                )
            else:
                problem = "These versions do not work together: " + reason[-600:]
            break
    if conflicts and not problem:
        problem = f"{', '.join(conflicts)}: the listed versions do not work with FinThesis's notebook tools."
        newer = True
    for item in packages:
        if item.status == "install":
            item.version = pins.get(canonicalize_name(item.name), "")
    if choices.newest:
        changed = [p.name for p in packages if p.specifier and p.status != "unavailable"]
        if changed:
            warnings.append("Newer versions than the project lists: " + ", ".join(changed) + ".")
    guesses = sum(p.guess and p.status == "install" for p in packages)
    if guesses:
        warnings.append(f"{guesses} packages are guesses from the imports in the code.")
    digest = hashlib.sha256(
        json.dumps(
            [
                python,
                choices.newest,
                choices.build,
                sorted(f"{p.name}=={p.version}" for p in packages),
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
        f"{p.name}=={p.version}" for p in plan.packages if p.status == "install" and p.version
    ]
    environment = management.create(
        paths,
        _environment_name(paths, project),
        python=plan.python,
        packages=pinned,
        progress=progress,
        allow_build=choices.build,
    )
    previous = plan.environment
    with WorkspaceOwnership(paths):
        assign(paths, project, environment.id)
        imported.update_record(project, environment=environment.id)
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
        # Fails while any editor has the project or one of its files open.
        for lock in [
            ".editor-lab.lock",
            *(p.name for p in project.directory.glob(".editor-*.lock")),
        ]:
            key = lock.removeprefix(".editor-").removesuffix(".lock")
            stack.enter_context(editors.exclusive(project, key))
        used = {associations(project).environment, record.environment}
        shutil.rmtree(project.directory)
    if environment and record.environment in used and record.environment:
        kept = _discard(paths, record.environment)
        if kept:
            return "Project deleted. Its environment was kept: " + kept
    return "Project deleted."
