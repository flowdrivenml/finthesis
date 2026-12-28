"""Set a registry up or update it without asking, when that cannot lose anything.

A database is created only where there is no sign of earlier data, and updated
only after a verified backup while nothing else is using it.
"""

import fcntl
import json
import os
import shutil
import sqlite3
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from forge.shared import compatibility
from forge.shared.database import backup, connection, migrations
from forge.shared.database.connection import database_dsn
from forge.shared.database.sqlite import open_database
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipError, WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import lifecycle
from forge.studio.session import private_directory, shared_directory

_SEEN = "registry-seen.json"
_RECORDS = 500


class SetupError(FinThesisError):
    """The database was left as it was, for the stated reason."""


class InUse(SetupError):
    """Something is using the database, so it must wait."""


def environment(testing: bool) -> str:
    return "testing" if testing else "production"


def remember(context: ApplicationContext, identity: str) -> None:
    """Keep the identity outside the checkout, to notice if the file goes away."""
    try:
        path = private_directory(context) / _SEEN
        path.write_text(json.dumps({"registry": identity}), encoding="utf-8")
        path.chmod(0o600)
    except (OSError, FinThesisError):
        pass


@contextmanager
def one_at_a_time(context: ApplicationContext) -> Generator[None]:
    """Studios starting together take turns, so only one creates or updates."""
    path = private_directory(context) / "database-setup.lock"
    with path.open("a") as handle:
        path.chmod(0o600)
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def unreachable(context: ApplicationContext) -> str:
    """Why Studio cannot tell whether there is a database. Empty when it can."""
    paths = context.paths
    data = paths.root / "data"
    if paths.data_root != data.resolve() and not paths.data_root.is_dir():
        return f"The data folder {paths.data_root} is not there. Is its drive connected?"
    folder = connection.registry_directory(paths.root)
    for path in (data, folder):
        if path.is_symlink() and not path.exists():
            return f"{path} points to a folder that is not there. Is its drive connected?"
    name = "finthesis_test.sqlite3" if context.testing else "finthesis.sqlite3"
    for path in (data, folder, folder / name):
        try:
            os.stat(path)
        except FileNotFoundError:
            continue
        except OSError:
            return f"Studio is not allowed to look at {path}. Check its permissions."
        needed = os.R_OK | os.W_OK | (os.X_OK if path.is_dir() else 0)
        if not os.access(path, needed):
            return f"Studio is not allowed to read and write {path}. Check its permissions."
    return ""


def _files(folder: Path) -> Iterator[Path]:
    def refuse(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error

    for current, directories, names in os.walk(folder, onerror=refuse):
        directories.sort()
        for name in sorted(names):
            yield Path(current) / name


def _registered_elsewhere(context: ApplicationContext) -> list[Path]:
    """Dataset folders the other environment's database already accounts for."""
    other = Path(database_dsn(context.paths.root, testing=not context.testing))
    if not other.is_file() or not other.stat().st_size:
        return []
    try:
        with closing(open_database(other, mode="ro")) as db:
            rows = db.execute(
                "SELECT storage_path,manifest_path FROM historical_datasets"
            ).fetchall()
    except (sqlite3.Error, ValueError):
        return []
    found: list[Path] = []
    for row in rows:
        for value in row:
            if value:
                path = Path(str(value))
                found.append((path if path.is_absolute() else context.paths.root / path).resolve())
    return found


def _purpose(registry: Path) -> str:
    """Which environment a saved database says it is, or nothing if it cannot say."""
    try:
        uri = registry.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute("SELECT purpose FROM forge_meta_database_identity").fetchone()
        return str(row[0]) if row else ""
    except sqlite3.Error:
        return ""


def signs(context: ApplicationContext) -> tuple[list[str], bool]:
    """What suggests this environment had data, and whether journals are left over.

    Raises OSError when a folder cannot be read, because then nothing is known.
    """
    paths = context.paths
    testing = context.testing
    mine, other = environment(testing), environment(not testing)
    found: list[str] = []
    leftovers = False

    folder = connection.registry_directory(paths.root)
    current = Path(database_dsn(paths.root, testing=testing))
    for suffix in ("-wal", "-shm"):
        journal = Path(str(current) + suffix)
        if os.path.lexists(journal):
            leftovers = True
            found.append(f"A journal file left by an earlier database: {journal}")
    prefixes = ("finthesis", "marketforge")
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            name = path.name
            if not name.startswith(prefixes) or name.endswith(("-wal", "-shm", ".lock")):
                continue
            is_testing = name.startswith(tuple(p + s for p in prefixes for s in ("_test", "_re")))
            if is_testing == testing and path != current:
                found.append(f"Another database file: {path}")

    saved = {paths.root / "data" / "backups", paths.data_root / "backups"}
    for backups in sorted(saved):
        databases = (p for p in _files(backups) if p.suffix == ".sqlite3")
        match = next((p for p in databases if _purpose(p) != other), None)
        if match:
            found.append(f"A database backup: {match}")

    elsewhere = _registered_elsewhere(context)
    datasets = [paths.datasets_dir]
    if testing:
        datasets.append(paths.data_root / "tests")
    for root in datasets:
        for path in _files(root):
            if (path.name == "manifest.json" or path.suffix == ".parquet") and not any(
                path.resolve().is_relative_to(registered) for registered in elsewhere
            ):
                found.append(f"Datasets: {root}")
                break

    for index, path in enumerate(p for p in _files(paths.runs_dir) if p.suffix == ".json"):
        if index >= _RECORDS:
            break
        try:
            record = json.loads(path.read_bytes()[: 1024 * 1024])
        except ValueError:
            continue
        if isinstance(record, dict):
            values = cast("dict[str, object]", record)
            if values.get("registry_id") and values.get("environment") != other:
                found.append(f"Run records of an earlier database: {paths.runs_dir}")
                break

    seen = private_directory(context) / _SEEN
    if seen.exists():
        found.append(f"Studio used a {mine.title()} database here before (noted in {seen})")
    try:
        layout = json.loads((shared_directory(context) / "layout.json").read_bytes())
        pinned = any(str(p.get("registry", "")).startswith(mine + ":") for p in layout["pins"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pinned = False
    if pinned:
        found.append(f"Pinned items in your sidebar belong to a {mine.title()} database")
    return found, leftovers


def users(context: ApplicationContext) -> list[str]:
    """Other FinThesis processes and connections that are using the database."""
    root, testing = context.paths.root, context.testing
    found = [
        f"A {notebook.editor} notebook" for notebook in lifecycle.discover_notebooks(root, testing)
    ]
    studio = lifecycle.verify_studio(lifecycle.state_folder(root, testing), root, testing)
    if studio and studio.pid != os.getpid():
        found.append("Another running Studio")
    try:
        with closing(open_database(Path(database_dsn(root, testing=testing)))) as db:
            db.execute("PRAGMA busy_timeout=0")
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("BEGIN EXCLUSIVE")
            db.execute("SELECT count(*) FROM sqlite_schema").fetchone()
            db.execute("ROLLBACK")
    except sqlite3.OperationalError as error:
        if "locked" not in str(error).lower() and "busy" not in str(error).lower():
            raise
        found.append("Another program that has the database open")
    return found


def create(context: ApplicationContext) -> str:
    """Make an empty registry with the ordinary migration code."""
    migrations.migrate_database(project_root=context.paths.root, testing=context.testing)
    with closing(
        open_database(Path(database_dsn(context.paths.root, testing=context.testing)), mode="ro")
    ) as db:
        identity = str(migrations.identity_of(db, context.testing))
    remember(context, identity)
    return identity


def update(context: ApplicationContext, *, copy_first: bool = True) -> str:
    """Back up, check the copy, then migrate as one transaction.

    Returns the backup file, or nothing when there was no data to copy. The
    caller holds the workspace.
    """
    paths = context.paths
    saved = ""
    if copy_first:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        folder = paths.root / "data" / "backups" / f"before-update-{stamp}-{uuid4().hex[:6]}"
        source = compatibility.existing_name(
            Path(database_dsn(paths.root, testing=context.testing))
        )
        try:
            saved = str(backup.backup_before_update(source, folder, testing=context.testing))
        except (FinThesisError, OSError) as error:
            # Only the folder this call made, holding a copy that did not pass.
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
            raise SetupError(
                "The backup failed, so your database was not changed. Check free disk space."
            ) from error
    try:
        migrations.migrate_database(project_root=paths.root, testing=context.testing)
    except FinThesisError as error:
        kept = f" Your backup is kept in {Path(saved).relative_to(paths.root)}." if saved else ""
        raise SetupError(
            "The update failed and was not applied. Nothing else was changed." + kept
        ) from error
    return saved


def update_when_free(context: ApplicationContext, open_now: list[str]) -> str:
    """Update only while no job or other process is using the database."""
    lock = WorkspaceOwnership(context.paths)
    try:
        lock.acquire()
    except OwnershipError as error:
        raise InUse("A task is writing to your workspace.") from error
    try:
        if busy := [*open_now, *users(context)]:
            raise InUse("Still in use: " + ", ".join(dict.fromkeys(busy)) + ".")
        return update(context)
    finally:
        lock.release()
