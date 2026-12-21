"""Build isolated uv revisions and publish a new interpreter only after verification."""

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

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
    return re.sub(r"[-_.]+", "-", value).lower()


def _requirements(items: Sequence[str], *, pins: bool = False) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in items:
        package, separator, version = value.partition("==")
        if not PACKAGE.fullmatch(package) or (
            (pins or separator) and not VERSION.fullmatch(version)
        ):
            raise FinThesisError("Use a package name or an exact pin such as seaborn==0.13.2.")
        key = normalize(package)
        if key == "finthesis" or key in result:
            raise FinThesisError("FinThesis and repeated package names are reserved.")
        result[key] = key + separator + version
    return result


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
    try:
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


def _inventory(python: Path, source: Path) -> tuple[str, list[str]]:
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


def _build(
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
    update: Sequence[str] = (),
) -> Environment:
    def stage(message: str) -> None:
        if progress:
            progress(message)

    if python not in PYTHONS:
        raise FinThesisError("Choose Python 3.12, 3.13 or 3.14.")
    direct = _requirements(requested)
    if pins is not None:
        _requirements(pins, pins=True)
    revision = str(uuid4())
    folder = verified_path(root(paths) / identity)
    folder.mkdir(mode=0o700, exist_ok=previous is not None)
    destination = folder / revision
    source = paths.root / "forge"
    if not (source / "uv.lock").is_file():
        source = Path(__file__).parents[2]
    if not (source / "uv.lock").is_file():
        raise FinThesisError("Choose an installed checkout with forge/uv.lock.")
    try:
        stage("Installing Python, FinThesis and the locked notebook tools")
        run_uv(
            "sync",
            "--project",
            str(source),
            "--frozen",
            "--extra",
            "studio",
            "--no-dev",
            "--python",
            python,
            target=destination,
            offline=offline,
        )
        executable = destination / "bin/python"
        project_pin, baseline = _inventory(executable, source)
        base = _requirements(baseline, pins=True)
        if set(base).intersection(direct):
            raise FinThesisError("A requested package belongs to the locked FinThesis toolchain.")
        if pins is not None and not set(baseline).issubset(pins):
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
        if direct:
            stage("Resolving research packages")
            with TemporaryDirectory(dir=folder) as temp:
                constraints = Path(temp) / "pins.txt"
                constraints.write_text(
                    project_pin + "\n" + "\n".join(pins if pins is not None else baseline) + "\n"
                )
                # Preserve unselected directly installed package versions across edits.
                installed = _requirements(previous.lock.packages, pins=True) if previous else {}
                targets = [
                    installed.get(key, spec) if key not in update else spec
                    for key, spec in direct.items()
                ]
                run_uv(
                    "pip",
                    "install",
                    "--python",
                    str(executable),
                    "--only-binary=:all:",
                    "--constraint",
                    str(constraints),
                    *targets,
                    offline=offline,
                )
        stage("Checking dependencies")
        run_uv("pip", "check", "--python", str(executable))
        installed_project, actual = _inventory(executable, source)
        if installed_project != project_pin:
            raise FinThesisError("The FinThesis package changed during installation.")
        _requirements(actual, pins=True)
        if pins is not None and sorted(pins) != actual:
            raise FinThesisError("Installed packages differ from the requested lock.")
        if not set(baseline).issubset(actual):
            raise FinThesisError("A requested package would modify the FinThesis toolchain.")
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
) -> Environment:
    """Provision a new isolated environment, optionally restoring exact versions."""
    if lock is not None and packages:
        raise FinThesisError("Choose either a lock or additional packages.")
    root(paths).mkdir(mode=0o700, parents=True, exist_ok=True)
    _assert_free(paths, name)
    identity = str(uuid4())
    return _build(
        paths,
        identity,
        name,
        lock.python if lock else python,
        lock.requested if lock else packages,
        offline,
        progress,
        pins=lock.packages if lock else None,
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
    """Replace package selection after dependency resolution in a fresh revision."""
    if not packages or action not in ("install", "update", "remove"):
        raise FinThesisError("Choose a package operation and supply package names.")
    if environment == STANDARD:
        raise FinThesisError("Standard research is protected. Create an isolated environment.")
    targets = _requirements(packages)
    with locked(paths, environment):
        env = load(paths, environment)
        direct = _requirements(env.lock.requested)
        for key, pin in targets.items():
            if action != "install" and key not in direct:
                raise FinThesisError("Choose a package you installed directly.")
            if action == "remove":
                del direct[key]
            else:
                direct[key] = pin
        return _build(
            paths,
            env.id,
            env.name,
            env.lock.python,
            tuple(direct.values()),
            offline,
            progress,
            previous=env,
            update=tuple(targets),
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
