"""One-way, restartable move of pre-research-layout projects on installation."""

import argparse
import errno
import fcntl
import hashlib
import os
import stat
import tomllib
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from forge.lab import projects
from forge.lab.tracking import files
from forge.shared import compatibility
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import resolve_project_root
from forge.shared.templates import Identity


@dataclass(frozen=True)
class Move:
    source: Path
    destination: Path
    identity: os.stat_result


def _entries(path: Path) -> list[Path]:
    with ExitStack() as stack:
        try:
            fd = projects.open_directory(stack, path)
        except FileNotFoundError:
            return []
        return [path / name for name in sorted(os.listdir(fd))]


def _locks(stack: ExitStack, root: Path) -> None:
    # Old JupyterLab/marimo processes inherited server.lock from their launcher,
    # even if Studio has since exited. The hashed profiles do not expose a path.
    home = Path.home()
    locks: list[Path] = []
    for testing in (True, False):
        key = hashlib.sha256(f"{root}:{testing}".encode()).hexdigest()[:24]
        locks.append(home / ".local/state/finthesis/studio" / key / "owner")
    for profile in _entries(home / ".local/share/finthesis/lab"):
        if not stat.S_ISDIR(profile.lstat().st_mode):
            continue
        locks.append(profile / "server.lock")
        locks.extend(folder / "server.lock" for folder in _entries(profile / "marimo"))
    for path in locks:
        try:
            with ExitStack() as parents:
                parent = projects.open_directory(parents, path.parent)
                descriptor = os.open(
                    path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
                )
        except FileNotFoundError:
            continue
        stack.callback(os.close, descriptor)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FinThesisError("Expected a regular managed session lock.")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise FinThesisError(
                "Save your work and stop Studio and all managed notebook servers before migrating."
            ) from exc


def _study_locks(stack: ExitStack, legacy: Path) -> None:
    for project in _entries(legacy / "experiments"):
        if not stat.S_ISDIR(project.lstat().st_mode):
            continue
        for path in _entries(project / "studies"):
            if not stat.S_ISDIR(path.lstat().st_mode):
                continue
            with ExitStack() as parents:
                parent = projects.open_directory(parents, path.parent)
                study = stack.enter_context(files.directory(parent, path.name))
            try:
                fcntl.flock(study, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise FinThesisError("Close the active study session before migrating.") from exc


def _identifiers(path: Path, group: str) -> tuple[str, ...]:
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        raise FinThesisError(f"Resolve the linked migration entry first: {path}")
    if group == "experiments" or path.name.startswith("."):
        return ()
    if stat.S_ISDIR(mode):
        with ExitStack() as stack:
            parent = projects.open_directory(stack, path)
            descriptor = "project.toml" if group == "research" else "template.toml"
            if not files.occupied(parent, descriptor):
                return ()
            if group == "research":
                project = projects.read_project(path, parent)
                return ("project name " + project.name.casefold(), "project UUID " + project.id)
            with files.regular(parent, descriptor) as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise FinThesisError(f"Oversized template descriptor in {path}")
            header = Identity.model_validate(tomllib.loads(raw.decode()).get("template"))
            return (f"template {header.name.casefold()}@{header.version}",)
    if group == "notebooks" and path.suffix in {".ipynb", ".py"}:
        return (f"template {path.stem.casefold()}@1.0.0",)
    return ()


def _check_links(source: Path, legacy: Path) -> None:
    """Internal relative links move intact. Never follow links while walking a tree."""

    def fail(error: OSError) -> None:
        raise error

    for folder, directories, names in os.walk(source, onerror=fail):
        for name in directories + names:
            link = Path(folder) / name
            if not link.is_symlink():
                continue
            target = link.readlink()
            if target.is_absolute():
                if not Path(os.path.normpath(target)).is_relative_to(legacy):
                    continue
            elif Path(os.path.abspath(link.parent / target)).is_relative_to(source):
                continue
            raise FinThesisError(f"Review this link before moving its containing directory: {link}")


def _plan(legacy: Path, target: Path) -> tuple[Move, ...]:
    moves: list[Move] = []
    for group, source, destination in (
        ("research", legacy / "research", target),
        ("experiments", legacy / "experiments", target / ".experiments"),
        ("notebooks", legacy / "templates/research/notebooks", target / "templates/notebooks"),
        ("projects", legacy / "templates/research/projects", target / "templates/projects"),
    ):
        old = _entries(source)
        existing = _entries(destination)
        if not old:
            continue
        identifiers: dict[str, Path] = {}
        names = {path.name.casefold() for path in existing}
        if group == "research":
            names.update(("templates", ".experiments"))
        for path in existing + old:
            if path.parent == source:
                if path.name.casefold() in names:
                    raise FinThesisError(
                        f"Research destination conflict: {destination / path.name}"
                    )
                names.add(path.name.casefold())
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    _check_links(path, legacy)
                moves.append(Move(path, destination / path.name, info))
            for key in _identifiers(path, group):
                if key in identifiers:
                    raise FinThesisError(f"Duplicate {key} in {identifiers[key]} and {path}.")
                identifiers[key] = path
    return tuple(moves)


def _move(item: Move) -> None:
    with ExitStack() as stack:
        src = projects.open_directory(stack, item.source.parent)
        dest = projects.open_directory(stack, item.destination.parent, create=True)
        if not os.path.samestat(
            item.identity, os.stat(item.source.name, dir_fd=src, follow_symlinks=False)
        ):
            raise FinThesisError(f"Migration source changed: {item.source}. Retry installation.")
        files.move_exclusive(src, item.source.name, dest, item.destination.name)


def _prune_empty(legacy: Path) -> None:
    for folder in (
        "templates/research/notebooks",
        "templates/research/projects",
        "templates/research",
        "templates",
        "research",
        "experiments",
        ".",
    ):
        path = legacy / folder
        try:
            with ExitStack() as stack:
                parent = projects.open_directory(stack, path.parent)
                os.rmdir(path.name, dir_fd=parent)
        except OSError as exc:
            if exc.errno not in {errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST}:
                raise


def migrate(root: Path, *, dry_run: bool = False) -> tuple[Move, ...]:
    """Preflight every identity before moving a complete project or template at a time."""
    root = root.resolve(strict=True)
    legacy = root / "workspace"
    target = root / "research"
    with ExitStack() as stack:
        try:
            if any(path.name == "project.toml" for path in _entries(target / "templates")):
                raise FinThesisError("Relocate the existing templates project before migrating.")
            if os.path.lexists(legacy):
                if not dry_run:
                    stack.enter_context(
                        acquire_file_lock(compatibility.existing_name(root / ".finthesis.lock"))
                    )
                moves = _plan(legacy, target)
                if moves:
                    _locks(stack, root)
                    _study_locks(stack, legacy)
                if dry_run:
                    return moves
                for item in moves:
                    _move(item)
                _prune_empty(legacy)
            else:
                moves = ()
            if not dry_run:
                for kind in ("projects", "notebooks"):
                    projects.open_directory(stack, target / "templates" / kind, create=True)
            return moves
        except (OSError, ValueError) as exc:
            raise FinThesisError(
                f"Research migration stopped ({exc}). Check both directories and retry. "
                "Existing destinations are never overwritten."
            ) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply the previewed moves.")
    try:
        for move in migrate(resolve_project_root(), dry_run=not parser.parse_args().apply):
            print(move.source, "→", move.destination)
    except FinThesisError as error:
        parser.error(str(error))
