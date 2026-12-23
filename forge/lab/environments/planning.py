"""Reviewed uv package plans and atomic research-environment revisions."""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import distributions
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, cast

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field

from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths

from . import management
from .management import Action, Progress
from .selection import STANDARD, Environment, Lock, interpreter, load, locked, root, write

PLAN_TTL = 10 * 60
MAX_PLANS = 128


class PlannedChange(BaseModel):
    name: str
    current_version: str | None = None
    proposed_version: str | None = None
    action: Literal["install", "upgrade", "downgrade", "remove", "promote"]
    kind: Literal["direct", "transitive", "managed"]
    requirement: str | None = None
    download_size: int | None = None


class RequirementChange(BaseModel):
    """A direct requirement before and after; ``None`` means not required directly."""

    name: str
    current: str | None = None
    proposed: str | None = None


class PackagePreview(BaseModel):
    plan_id: str
    environment_id: str
    environment_name: str
    revision: str
    expires_at: int
    changes: list[PlannedChange] = Field(default_factory=list[PlannedChange])
    requirements: list[RequirementChange] = Field(default_factory=list[RequirementChange])
    messages: list[str] = Field(default_factory=list[str])
    package_count: int
    download_size: int | None = None


class ApplyResult(BaseModel):
    environment: Environment
    message: str
    changed: bool


@dataclass(frozen=True)
class _StoredPlan:
    preview: PackagePreview
    environment: Environment
    packages: tuple[str, ...]
    requested: tuple[str, ...]
    offline: bool


_PLANS: dict[str, _StoredPlan] = {}
_PLAN_LOCK = threading.Lock()


def _pin_version(pin: str | None) -> str | None:
    return pin.partition("==")[2] if pin is not None else None


def _active_requirements(source: Path) -> list[str]:
    result: list[str] = []
    for value in management.managed_requirements(source):
        requirement = Requirement(value)
        result.append(management.normalize(requirement.name) + str(requirement.specifier))
    return result


def _parse_uv_changes(output: str) -> list[dict[str, str]]:
    start = output.find("{")
    if start < 0:
        raise FinThesisError("uv did not return a structured package plan.")
    try:
        payload, _ = json.JSONDecoder().raw_decode(output[start:])
    except ValueError as exc:
        raise FinThesisError("uv returned an invalid package plan.") from exc
    document = cast(dict[str, Any], payload) if isinstance(payload, dict) else {}
    if not isinstance(document.get("changes"), list):
        raise FinThesisError("uv returned an invalid package plan.")
    changes: list[dict[str, str]] = []
    for entry in cast(list[object], document["changes"]):
        if not isinstance(entry, dict):
            raise FinThesisError("uv returned an invalid package operation.")
        item = cast(dict[str, Any], entry)
        name = item.get("name")
        action = item.get("action")
        version = item.get("version")
        if not isinstance(name, str) or action not in {"installed", "updated", "uninstalled"}:
            raise FinThesisError("uv returned an unsupported package operation.")
        if action != "uninstalled" and (not isinstance(version, str) or not version):
            raise FinThesisError("uv returned a package operation without a version.")
        changes.append(
            {
                "name": management.normalize(name),
                "action": str(action),
                "version": str(version) if version is not None else "",
            }
        )
    return changes


def _dependents(python: Path, python_version: str, installed: set[str]) -> dict[str, set[str]]:
    folder = python.parent.parent / "lib" / f"python{python_version}" / "site-packages"
    if not folder.is_dir():
        return {}
    marker_environment = cast(dict[str, str], default_environment())
    marker_environment["python_version"] = python_version
    marker_environment["python_full_version"] = python_version + ".0"
    marker_environment["extra"] = ""
    result: dict[str, set[str]] = {}
    for distribution in distributions(path=[str(folder)]):
        raw_name = distribution.metadata.get("Name")
        if not raw_name:
            continue
        dependent = management.normalize(raw_name)
        for raw_requirement in distribution.requires or ():
            try:
                requirement = Requirement(raw_requirement)
            except InvalidRequirement:
                continue
            if requirement.marker and not requirement.marker.evaluate(marker_environment):
                continue
            dependency = management.normalize(requirement.name)
            if dependency in installed and dependency != dependent:
                result.setdefault(dependency, set()).add(dependent)
    return result


def _remove_names(values: Sequence[str]) -> dict[str, str]:
    names = management.parse_requirements(values)
    if any(requirement != name for name, requirement in names.items()):
        raise FinThesisError("Choose package names without version requirements for removal.")
    return names


def _managed_constraint(source: Path, name: str) -> str:
    return next(
        (
            value
            for value in management.managed_requirements(source)
            if management.normalize(Requirement(value).name) == name
        ),
        "the FinThesis application runtime",
    )


def _applied(current: Mapping[str, str], operations: list[dict[str, str]]) -> dict[str, str]:
    """The package set uv's reported operations would leave behind."""
    result = dict(current)
    for change in sorted(operations, key=lambda item: item["action"] != "uninstalled"):
        if change["action"] == "uninstalled":
            result.pop(change["name"], None)
        else:
            result[change["name"]] = f"{change['name']}=={change['version']}"
    result.pop("finthesis", None)
    return result


def _prune_plans() -> None:
    now = int(time.time())
    with _PLAN_LOCK:
        expired = [key for key, value in _PLANS.items() if value.preview.expires_at <= now]
        for key in expired:
            _PLANS.pop(key, None)
        while len(_PLANS) >= MAX_PLANS:
            oldest = min(_PLANS, key=lambda key: _PLANS[key].preview.expires_at)
            _PLANS.pop(oldest, None)


def _package_changes(
    current: Mapping[str, str],
    proposed: Mapping[str, str],
    before_direct: Mapping[str, str],
    after_direct: Mapping[str, str],
    protected: set[str],
) -> list[PlannedChange]:
    changes: list[PlannedChange] = []
    for name in sorted(set(current) | set(proposed)):
        old_version = _pin_version(current.get(name))
        new_version = _pin_version(proposed.get(name))
        if old_version == new_version:
            continue
        if old_version is None:
            action: Literal["install", "upgrade", "downgrade", "remove", "promote"] = "install"
        elif new_version is None:
            action = "remove"
        else:
            try:
                action = "upgrade" if Version(new_version) > Version(old_version) else "downgrade"
            except InvalidVersion:
                action = "upgrade"
        direct = name in after_direct or name in before_direct
        changes.append(
            PlannedChange(
                name=name,
                current_version=old_version,
                proposed_version=new_version,
                action=action,
                kind="managed" if name in protected else "direct" if direct else "transitive",
                requirement=after_direct.get(name),
            )
        )
    for name, requirement in sorted(after_direct.items()):
        if name in before_direct or name not in current or proposed.get(name) != current.get(name):
            continue
        version = _pin_version(current[name])
        changes.append(
            PlannedChange(
                name=name,
                current_version=version,
                proposed_version=version,
                action="promote",
                kind="direct",
                requirement=requirement,
            )
        )
    return sorted(changes, key=lambda item: (item.action == "promote", item.name))


def preview(
    paths: ProjectPaths,
    environment: str,
    *,
    requirements: Sequence[str] = (),
    remove: Sequence[str] = (),
    upgrade: Sequence[str] = (),
    unconstrain: Sequence[str] = (),
    offline: bool = False,
    progress: Progress | None = None,
) -> PackagePreview:
    """Resolve one reviewed set against the selected interpreter without modifying it."""
    if environment == STANDARD:
        raise FinThesisError("Standard research is protected. Create an isolated environment.")
    if not requirements and not remove:
        raise FinThesisError("Select at least one package change before reviewing it.")
    if len(requirements) > 128 or len(remove) > 128:
        raise FinThesisError("Review at most 128 package selections at a time.")
    source = management.source_checkout(paths)
    requested_additions = management.parse_requirements(requirements)
    requested_removals = _remove_names(remove)
    requested_upgrades = _remove_names(upgrade)
    dropped_constraints = _remove_names(unconstrain)
    if not set(dropped_constraints).issubset(requested_additions):
        raise FinThesisError("Select each package whose constraint you want to remove.")
    if set(requested_additions).intersection(requested_removals):
        raise FinThesisError("A package cannot be installed and removed in the same review.")
    if not set(requested_upgrades).issubset(requested_additions):
        raise FinThesisError("Choose a version requirement for each package marked for upgrade.")

    def stage(message: str) -> None:
        if progress:
            progress(message)

    with locked(paths, environment, shared=True):
        previous = load(paths, environment)
        python = interpreter(paths, environment)
        project_pin, actual = management.read_inventory(python, source)
        if tuple(actual) != previous.lock.packages:
            raise FinThesisError(
                "Installed packages changed outside FinThesis. Refresh the environment inventory before reviewing changes."
            )
        current = management.parse_requirements(actual, pins=True)
        previous_direct = management.parse_requirements(previous.lock.requested)
        desired_direct = dict(previous_direct)
        protected = management.managed_names(source)
        messages: list[str] = []
        additions: dict[str, str] = {}

        for name, requirement_text in list(requested_additions.items()):
            requirement = Requirement(requirement_text)
            kept = previous_direct.get(name)
            # A bare name selects the package. It never drops a saved constraint.
            if kept and not requirement.specifier and name not in dropped_constraints:
                requirement_text = requested_additions[name] = kept
                requirement = Requirement(kept)
            pin = current.get(name)
            installed_version = _pin_version(pin)
            if name in protected:
                if (
                    installed_version
                    and requirement.specifier.contains(installed_version, prereleases=True)
                    and name not in requested_upgrades
                ):
                    messages.append(
                        f"{name} {installed_version} is already installed and managed by FinThesis."
                    )
                    continue
                have = f"{name} {installed_version}" if installed_version else name
                raise FinThesisError(
                    f"{have} is managed by FinThesis ({_managed_constraint(source, name)}) to keep "
                    f"notebooks and the application compatible, so '{requirement_text}' cannot be "
                    "applied. Keep the managed version, or choose a package FinThesis does not manage."
                )
            desired_direct[name] = requirement_text
            additions[name] = requirement_text
            if installed_version and name not in requested_upgrades:
                try:
                    satisfied = requirement.specifier.contains(
                        Version(installed_version), prereleases=True
                    )
                except InvalidVersion:
                    satisfied = False
                if satisfied:
                    verb = (
                        "promoted to a direct requirement"
                        if name not in previous_direct
                        else "already installed"
                    )
                    messages.append(f"{name} {installed_version} is {verb}.")

        for name in requested_removals:
            if name in protected:
                raise FinThesisError(
                    f"{name} is managed by FinThesis ({_managed_constraint(source, name)}) "
                    "and cannot be removed."
                )
            if name not in current:
                raise FinThesisError(f"{name} is not installed in {previous.name}.")
            desired_direct.pop(name, None)

        dependents = _dependents(python, previous.lock.python, set(current))
        blockers = sorted(
            (name, dependent)
            for name in requested_removals
            for dependent in dependents.get(name, set())
            if dependent not in requested_removals
        )
        if blockers:
            name, dependent = blockers[0]
            more = len(blockers) - 1
            suffix = f" and {more} other package(s)" if more else ""
            raise FinThesisError(
                f"Cannot remove {name}; it is required by {dependent}{suffix}. Remove or change those packages first."
            )

        install_specs: list[str] = []
        for name, value in additions.items():
            installed_version = _pin_version(current.get(name))
            if installed_version and name not in requested_upgrades:
                try:
                    if Requirement(value).specifier.contains(
                        Version(installed_version), prereleases=True
                    ):
                        continue
                except InvalidVersion:
                    pass
            install_specs.append(value)

        constraints = [project_pin, *_active_requirements(source)]
        for name in previous_direct:
            if name in additions or name in requested_removals:
                continue
            version = _pin_version(current.get(name))
            if version:
                constraints.append(f"{name}=={version}")

        stage("Resolving package changes with uv")
        final_packages = dict(current)
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            constraint_file = folder / "constraints.txt"
            constraint_file.write_text("\n".join(sorted(set(constraints))) + "\n")
            if install_specs:
                command = [
                    "pip",
                    "install",
                    "--python",
                    str(python),
                    "--dry-run",
                    "--output-format",
                    "json",
                    "--only-binary=:all:",
                    "--constraint",
                    str(constraint_file),
                ]
                for name in sorted(requested_upgrades):
                    command.extend(("--upgrade-package", name))
                command.extend(install_specs)
                resolution = _parse_uv_changes(management.run_uv(*command, offline=offline))
                for change in resolution:
                    name = change["name"]
                    if change["action"] == "uninstalled":
                        final_packages.pop(name, None)
                    else:
                        final_packages[name] = f"{name}=={change['version']}"
            for name in requested_removals:
                final_packages.pop(name, None)

            if requested_removals:
                stage("Checking the reviewed removal set with uv")
                requirement_file = folder / "resolved.txt"
                requirement_file.write_text(
                    "\n".join(sorted((*final_packages.values(), project_pin))) + "\n"
                )
                validated = _parse_uv_changes(
                    management.run_uv(
                        "pip",
                        "install",
                        "--python",
                        str(python),
                        "--dry-run",
                        "--exact",
                        "--output-format",
                        "json",
                        "--only-binary=:all:",
                        "--constraint",
                        str(constraint_file),
                        "--requirement",
                        str(requirement_file),
                        offline=offline,
                    )
                )
                result = _applied(current, validated)
                restored = sorted(set(requested_removals).intersection(result))
                if restored:
                    raise FinThesisError(
                        f"Cannot remove {restored[0]}; it is still required by the reviewed dependency set."
                    )
                # Checked as one final set: installs and updates reviewed above are expected.
                differing = sorted(
                    name
                    for name in set(result) | set(final_packages)
                    if result.get(name) != final_packages.get(name)
                )
                if differing:
                    raise FinThesisError(
                        f"uv changed the reviewed plan for {differing[0]}. Review package changes again."
                    )

        if len(final_packages) > 1024:
            raise FinThesisError("Resolved environment exceeds the supported package limit.")
        requested_after = tuple(desired_direct[name] for name in sorted(desired_direct))
        proposed = sorted(final_packages.values())
        changes = _package_changes(
            current,
            final_packages,
            previous_direct,
            desired_direct,
            protected,
        )
        requirement_changes = [
            RequirementChange(
                name=name,
                current=previous_direct.get(name),
                proposed=desired_direct.get(name),
            )
            for name in sorted(set(previous_direct) | set(desired_direct))
            if previous_direct.get(name) != desired_direct.get(name)
        ]
        if not changes and not messages and not requirement_changes:
            messages.append("No dependency changes are needed.")
        if len(messages) > 128:
            messages = messages[:128]
        plan_id = secrets.token_urlsafe(24)
        expires_at = int(time.time()) + PLAN_TTL
        response = PackagePreview(
            plan_id=plan_id,
            environment_id=previous.id,
            environment_name=previous.name,
            revision=previous.revision,
            expires_at=expires_at,
            changes=changes,
            requirements=requirement_changes,
            messages=messages,
            package_count=len(proposed),
        )
        stored = _StoredPlan(
            preview=response,
            environment=previous,
            packages=tuple(proposed),
            requested=requested_after,
            offline=offline,
        )
        _prune_plans()
        with _PLAN_LOCK:
            _PLANS[plan_id] = stored
        return response


def apply_preview(
    paths: ProjectPaths,
    environment: str,
    plan_id: str,
    *,
    progress: Progress | None = None,
) -> ApplyResult:
    """Apply only the exact package set reviewed by the caller."""
    with _PLAN_LOCK:
        stored = _PLANS.get(plan_id)
    if stored is None or stored.preview.expires_at <= int(time.time()):
        with _PLAN_LOCK:
            _PLANS.pop(plan_id, None)
        raise FinThesisError("Package preview expired. Review the changes again.")
    if environment != stored.environment.id:
        raise FinThesisError("Package preview belongs to another environment.")

    with locked(paths, environment):
        current = load(paths, environment)
        if current != stored.environment:
            with _PLAN_LOCK:
                _PLANS.pop(plan_id, None)
            raise FinThesisError(
                "Environment changed after the preview. Resolve the package changes again."
            )
        if tuple(current.lock.packages) == stored.packages:
            if tuple(current.lock.requested) == stored.requested:
                with _PLAN_LOCK:
                    _PLANS.pop(plan_id, None)
                return ApplyResult(
                    environment=current,
                    message="; ".join(stored.preview.messages)
                    or "No dependency changes were needed.",
                    changed=False,
                )
            updated = current.model_copy(
                update={
                    "modified": int(time.time()),
                    "lock": Lock(
                        python=current.lock.python,
                        packages=current.lock.packages,
                        requested=stored.requested,
                    ),
                }
            )
            with acquire_file_lock(root(paths) / "catalogue.lock"):
                if load(paths, environment) != current:
                    with _PLAN_LOCK:
                        _PLANS.pop(plan_id, None)
                    raise FinThesisError("Environment changed while saving package requirements.")
                write(root(paths) / (environment + ".json"), updated)
            result = ApplyResult(
                environment=updated,
                message="Saved direct requirements without rebuilding the interpreter.",
                changed=True,
            )
        else:
            record = management.build_revision(
                paths,
                current.id,
                current.name,
                current.lock.python,
                stored.requested,
                stored.offline,
                progress,
                pins=stored.packages,
                previous=current,
            )
            result = ApplyResult(
                environment=record,
                message="Applied the reviewed uv package plan.",
                changed=True,
            )
    with _PLAN_LOCK:
        _PLANS.pop(plan_id, None)
    return result


def apply_direct_change(
    paths: ProjectPaths,
    environment: str,
    action: Action,
    packages: Sequence[str],
    *,
    offline: bool = False,
    progress: Progress | None = None,
) -> Environment:
    """CLI adapter: resolve first, then apply the same verified plan immediately."""
    if not packages or action not in {"install", "update", "remove"}:
        raise FinThesisError("Choose a package operation and supply package names.")
    selected = preview(
        paths,
        environment,
        requirements=packages if action != "remove" else (),
        remove=packages if action == "remove" else (),
        upgrade=packages if action == "update" else (),
        offline=offline,
        progress=progress,
    )
    return apply_preview(paths, environment, selected.plan_id, progress=progress).environment
