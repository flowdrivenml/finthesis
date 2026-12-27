"""Build isolated uv revisions and publish a new interpreter only after verification."""

import os
import re
import shutil
import signal
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable, Sequence
from contextlib import suppress
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, cast
from uuid import uuid4

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, TypeAdapter

from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text

from .selection import (
    STANDARD,
    UUID,
    Environment,
    Lock,
    associations,
    directory,
    load,
    locked,
    root,
    verified_path,
    write,
)

type Progress = Callable[[str], None]
type Action = Literal["install", "update", "remove"]
PACKAGE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,94}[A-Za-z0-9])?")
VERSION = re.compile(r"[0-9][A-Za-z0-9.+!_-]{0,80}")
PYTHONS = ("3.12", "3.13", "3.14")


def normalize(value: str) -> str:
    return str(canonicalize_name(value))


def parse_requirements(items: Sequence[str], *, pins: bool = False) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in items:
        if not value or len(value) > 192:
            raise FinThesisError(
                "Enter a package name with an optional PEP 440 version requirement."
            )
        try:
            requirement = Requirement(value)
        except InvalidRequirement as exc:
            raise FinThesisError(
                "Enter a package name with an optional PEP 440 version requirement."
            ) from exc
        if (
            not PACKAGE.fullmatch(requirement.name)
            or requirement.url is not None
            or requirement.marker is not None
            or requirement.extras
        ):
            raise FinThesisError(
                "Use package names and version specifiers only; URLs, extras and environment markers are disabled."
            )
        key = normalize(requirement.name)
        if key == "finthesis":
            raise FinThesisError("FinThesis is reserved for the managed application runtime.")
        specifiers = tuple(requirement.specifier)
        if pins:
            if (
                len(specifiers) != 1
                or specifiers[0].operator != "=="
                or specifiers[0].version.endswith(".*")
            ):
                raise FinThesisError("Environment locks must contain exact package versions.")
            try:
                Version(specifiers[0].version)
            except InvalidVersion as exc:
                raise FinThesisError(
                    "Environment locks must contain valid exact versions."
                ) from exc
        normalized = key + str(requirement.specifier)
        previous = result.get(key)
        if previous is not None and previous != normalized:
            raise FinThesisError(
                f"Package {key} appears more than once with different requirements. Combine them into one specifier."
            )
        result[key] = normalized
    return result


# Set by a caller that can cancel. uv is then stopped when the event is set.
cancellation: ContextVar[threading.Event | None] = ContextVar("uv_cancellation", default=None)


def _run_cancellable(
    args: list[str], env: dict[str, str], cancel: threading.Event
) -> subprocess.CompletedProcess[str]:
    if cancel.is_set():
        raise FinThesisError("The package change was cancelled.")
    with subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    ) as child:
        deadline = time.monotonic() + 600
        while True:
            try:
                out, err = child.communicate(timeout=0.2)
                return subprocess.CompletedProcess(args, child.returncode, out, err)
            except subprocess.TimeoutExpired:
                if cancel.is_set() or time.monotonic() > deadline:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    child.communicate()
                    raise FinThesisError(
                        "The package change was cancelled."
                        if cancel.is_set()
                        else "Cannot complete uv operation. Verify uv, disk space and network access."
                    ) from None


def run_uv(*command: str, offline: bool = False, target: Path | None = None) -> str:
    executable = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
    args = [executable, "--no-config", "--no-progress"]
    if offline:
        args.append("--offline")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("UV_", "PYTHON", "VIRTUAL_ENV", "CONDA_PREFIX", "JUPYTER", "PIP_"))
        or key in {"UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE", "UV_PYTHON_DOWNLOADS"}
    }
    env["UV_LINK_MODE"] = "copy"
    if target:
        env["UV_PROJECT_ENVIRONMENT"] = str(target)
    cancel = cancellation.get()
    try:
        if cancel:
            result = _run_cancellable([*args, *command], env, cancel)
        else:
            result = subprocess.run(
                [*args, *command],
                capture_output=True,
                text=True,
                env=env,
                timeout=600,
                stdin=subprocess.DEVNULL,
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FinThesisError(
            "Cannot complete uv operation. Verify uv, disk space and network access."
        ) from exc
    if result.returncode:
        reason = safe_text(result.stderr or result.stdout)
        raise FinThesisError(f"uv failed. {reason[-1100:]}")
    return result.stdout


class _Distribution(BaseModel):
    name: str
    version: str
    editable_project_location: str | None = None


def read_inventory(python: Path, source: Path) -> tuple[str, list[str]]:
    listing = run_uv("pip", "list", "--format", "json", "--python", str(python))
    packages = TypeAdapter(list[_Distribution]).validate_json(listing)
    project = next((p for p in packages if p.name == "finthesis"), None)
    if (
        project is None
        or project.editable_project_location is None
        or Path(project.editable_project_location).resolve() != source.resolve()
        or not VERSION.fullmatch(project.version)
    ):
        raise FinThesisError("The environment must use this checkout's FinThesis package.")
    return "finthesis==" + project.version, sorted(
        normalize(p.name) + "==" + p.version for p in packages if p is not project
    )


def source_checkout(paths: ProjectPaths) -> Path:
    source = paths.root / "forge"
    if not (source / "uv.lock").is_file():
        source = Path(__file__).parents[2]
    if not (source / "uv.lock").is_file():
        raise FinThesisError("Choose an installed checkout with forge/uv.lock.")
    return source


def managed_requirements(source: Path) -> tuple[str, ...]:
    """Return direct application and notebook-runtime constraints, not every transitive pin."""
    try:
        project = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        dependencies = project.get("dependencies", [])
        extras = project.get("optional-dependencies", {})
        research = cast(dict[str, Any], extras).get("research-runtime", [])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise FinThesisError("Cannot read the managed research-runtime requirements.") from exc
    if not isinstance(dependencies, list) or not isinstance(research, list):
        raise FinThesisError("Invalid managed research-runtime requirements.")
    entries = (*cast(list[object], dependencies), *cast(list[object], research))
    result = tuple(value for value in entries if isinstance(value, str))
    try:
        for value in result:
            Requirement(value)
    except InvalidRequirement as exc:
        raise FinThesisError("Invalid managed research-runtime requirement.") from exc
    return result


def managed_names(source: Path) -> set[str]:
    return {normalize(Requirement(value).name) for value in managed_requirements(source)} | {
        "finthesis"
    }


def _verify_managed(packages: Sequence[str], source: Path) -> None:
    installed = parse_requirements(packages, pins=True)
    for value in managed_requirements(source):
        requirement = Requirement(value)
        version_pin = installed.get(normalize(requirement.name))
        if version_pin is None:
            raise FinThesisError(f"Required managed package {requirement.name} is missing.")
        version = version_pin.partition("==")[2]
        try:
            parsed = Version(version)
        except InvalidVersion as exc:
            raise FinThesisError(
                f"Managed package {requirement.name} has an invalid version."
            ) from exc
        if requirement.specifier and not requirement.specifier.contains(parsed, prereleases=True):
            raise FinThesisError(
                f"{requirement.name} {version} does not satisfy managed requirement {value}."
            )


def disk_size(path: Path) -> int:
    total = 0
    for parent, _, names in os.walk(path):
        for name in names:
            try:
                total += (Path(parent) / name).lstat().st_size
            except FileNotFoundError:
                continue
    return total


def all_managed(paths: ProjectPaths) -> list[Environment]:
    return [
        load(paths, file.stem)
        for file in sorted(root(paths).glob("*.json"))
        if UUID.fullmatch(file.stem)
    ]


def resolve(paths: ProjectPaths, selector: str) -> str:
    """CLI names are unique in a checkout. Persistent references use IDs."""
    if selector == STANDARD:
        return selector
    for env in all_managed(paths):
        if selector in (env.id, env.name):
            return env.id
    raise FinThesisError("Unknown environment. Check ft env list.")


def _assert_free(paths: ProjectPaths, label: str) -> None:
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", label)
        or label.lower() == STANDARD
        or UUID.fullmatch(label.lower())
    ):
        raise FinThesisError(
            "Use 1–64 letters, digits, hyphens or underscores. Start with a letter or digit and avoid reserved names."
        )
    if any(item.name.casefold() == label.casefold() for item in all_managed(paths)):
        raise FinThesisError("Environment name already in use.")


def build_revision(
    paths: ProjectPaths,
    identity: str,
    name: str,
    python: str,
    requested: Sequence[str],
    offline: bool,
    progress: Progress | None,
    *,
    pins: Sequence[str] | None = None,
    previous: Environment | None = None,
    allow_build: bool = False,
    binary_only: Sequence[str] = (),
) -> Environment:
    def stage(message: str) -> None:
        if progress:
            progress(message)

    if python not in PYTHONS:
        raise FinThesisError("Choose Python 3.12, 3.13 or 3.14.")
    direct = parse_requirements(requested)
    if pins is not None:
        parse_requirements(pins, pins=True)
    revision = str(uuid4())
    folder = verified_path(root(paths) / identity)
    folder.mkdir(mode=0o700, exist_ok=previous is not None)
    destination = folder / revision
    source = source_checkout(paths)
    try:
        stage("Installing Python, FinThesis and minimal notebook tools")
        run_uv(
            "sync",
            "--project",
            str(source),
            "--frozen",
            "--extra",
            "research-runtime",
            "--no-dev",
            "--python",
            python,
            target=destination,
            offline=offline,
        )
        executable = destination / "bin/python"
        project_pin, baseline = read_inventory(executable, source)
        baseline_map = parse_requirements(baseline, pins=True)
        protected = managed_names(source)
        # A managed package that already satisfies the request is not a change.
        for managed in sorted(set(direct).intersection(protected)):
            installed = baseline_map.get(managed, "").partition("==")[2]
            if not installed or not Requirement(direct[managed]).specifier.contains(
                installed, prereleases=True
            ):
                constraint = next(
                    (
                        value
                        for value in managed_requirements(source)
                        if normalize(Requirement(value).name) == managed
                    ),
                    "the FinThesis notebook runtime",
                )
                raise FinThesisError(
                    f"{direct[managed]} is incompatible with {managed} {installed}, "
                    f"which FinThesis manages ({constraint})."
                )
            stage(f"{managed} {installed} is managed and already installed")
            del direct[managed]
        if pins is not None and previous is None:
            locked_packages = parse_requirements(pins, pins=True)
            if any(locked_packages.get(name) != pin for name, pin in baseline_map.items()):
                raise FinThesisError("Lock requires another FinThesis toolchain or platform.")
        stage("Installing editor defaults")
        try:
            subprocess.run(
                [str(executable), "-I", "-m", "forge.studio.lab_install"],
                check=True,
                capture_output=True,
                timeout=60,
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise FinThesisError("Could not install managed JupyterLab components.") from exc
        if pins is not None:
            stage("Installing reviewed package versions")
            with TemporaryDirectory(dir=folder) as temp:
                requirements = Path(temp) / "requirements.txt"
                requirements.write_text("\n".join(pins) + "\n")
                run_uv(
                    "pip",
                    "install",
                    "--python",
                    str(executable),
                    "--no-deps",
                    "--only-binary=:all:",
                    "--requirement",
                    str(requirements),
                    offline=offline,
                )
        elif direct:
            stage("Resolving research packages")
            with TemporaryDirectory(dir=folder) as temp:
                constraints = Path(temp) / "managed-constraints.txt"
                constraints.write_text(
                    project_pin + "\n" + "\n".join(managed_requirements(source)) + "\n"
                )
                run_uv(
                    "pip",
                    "install",
                    "--python",
                    str(executable),
                    # Building a package runs its code, so it is asked for first.
                    *(
                        ([f"--only-binary={','.join(binary_only)}"] if binary_only else [])
                        if allow_build
                        else ["--only-binary=:all:"]
                    ),
                    "--constraint",
                    str(constraints),
                    *direct.values(),
                    offline=offline,
                )

        stage("Checking dependencies")
        run_uv("pip", "check", "--python", str(executable))
        installed_project, actual = read_inventory(executable, source)
        if installed_project != project_pin:
            raise FinThesisError("The FinThesis package changed during installation.")
        parse_requirements(actual, pins=True)
        if pins is not None and sorted(pins) != actual:
            raise FinThesisError("Installed packages differ from the requested lock.")
        _verify_managed(actual, source)
        stage("Recording the verified lock")
        env = Environment(
            id=identity,
            name=name,
            revision=revision,
            modified=int(time.time()),
            size=disk_size(destination),
            lock=Lock(python=python, packages=tuple(actual), requested=tuple(direct.values())),
        )
        with acquire_file_lock(root(paths) / "catalogue.lock"):
            if previous is None:
                _assert_free(paths, name)
            elif load(paths, identity) != previous:
                raise FinThesisError("Environment changed during package installation.")
            write(root(paths) / (identity + ".json"), env)
    except BaseException:
        # A signal can arrive immediately after the descriptor rename. Never
        # tear down the newly selected interpreter in that case.
        descriptor = root(paths) / (identity + ".json")
        if descriptor.exists() and load(paths, identity).revision == revision:
            raise
        shutil.rmtree(destination, ignore_errors=True)
        if previous is None:
            try:
                folder.rmdir()
            except OSError:
                pass
        raise
    if previous:
        shutil.rmtree(directory(paths, previous), ignore_errors=True)
    return env


def create(
    paths: ProjectPaths,
    name: str,
    *,
    python: str = "3.13",
    packages: Sequence[str] = (),
    lock: Lock | None = None,
    offline: bool = False,
    progress: Progress | None = None,
    allow_build: bool = False,
    binary_only: Sequence[str] = (),
) -> Environment:
    """Provision a new isolated environment, optionally restoring exact versions."""
    if lock is not None and packages:
        raise FinThesisError("Choose either a lock or additional packages.")
    root(paths).mkdir(mode=0o700, parents=True, exist_ok=True)
    _assert_free(paths, name)
    identity = str(uuid4())
    return build_revision(
        paths,
        identity,
        name,
        lock.python if lock else python,
        lock.requested if lock else packages,
        offline,
        progress,
        pins=lock.packages if lock else None,
        allow_build=allow_build,
        binary_only=binary_only,
    )


def change(
    paths: ProjectPaths,
    environment: str,
    action: Action,
    packages: Sequence[str],
    *,
    offline: bool = False,
    progress: Progress | None = None,
) -> Environment:
    """Resolve through uv, then publish an isolated revision for CLI callers."""
    from .planning import apply_direct_change

    return apply_direct_change(
        paths, environment, action, packages, offline=offline, progress=progress
    )


def delete(paths: ProjectPaths, environment: str, *, confirm: str) -> None:
    """Require the exact environment name and no active leases or references."""
    if environment == STANDARD:
        raise FinThesisError("Standard research is protected.")
    with locked(paths, environment):
        env = load(paths, environment)
        if confirm != env.name:
            raise FinThesisError("Confirm deletion with the exact environment name.")
        if any(
            environment in (item.environment, *item.notebooks.values())
            for item in (associations(project) for project in projects.discover(paths).projects)
        ):
            raise FinThesisError("Reassign associated projects and notebooks before deleting.")
        folder = directory(paths, env)
        if folder.is_dir():
            shutil.rmtree(folder)
        (root(paths) / (env.id + ".json")).unlink()
        if not any(folder.parent.iterdir()):
            folder.parent.rmdir()
