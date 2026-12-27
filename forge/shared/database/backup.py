"""Forge registry/config backup and guarded restore only to new disposable databases."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from forge.historical.engine.process import ProcessControl
from forge.shared.database.connection import expected_database
from forge.shared.database.migrations import (
    MIGRATED_SCHEMAS,
    history,
    identity_of,
    require_current,
)
from forge.shared.database.sqlite import open_database
from forge.shared.database.testing import testing_connection
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

SCHEMAS = ("forge_meta", *MIGRATED_SCHEMAS)


def snapshot(
    source: Path, target: Path, control: ProcessControl | None, *, renew: bool = False
) -> str:
    deadline = time.monotonic() + 300

    def progress(status: int, remaining: int, total: int) -> None:
        if time.monotonic() > deadline or (control and control.cancelled):
            raise FinThesisError("SQLite snapshot cancelled or timed out.")

    try:
        with (
            closing(open_database(source, mode="ro")) as src,
            closing(open_database(target, mode="rwc")) as dest,
        ):
            src.backup(dest, pages=128, progress=progress)
            identity = require_current(dest, True)
            if (
                dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or dest.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise FinThesisError("SQLite integrity validation failed.")
            if renew:
                dest.execute(
                    "UPDATE forge_meta_database_identity SET database_id=? WHERE singleton",
                    (str(uuid4()),),
                )
            dest.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            if not renew:
                dest.execute("PRAGMA journal_mode=DELETE")
            else:
                dest.execute("PRAGMA journal_mode=WAL")
            return str(identity)
    except sqlite3.Error as error:
        raise FinThesisError("Could not verify the SQLite snapshot.") from error


def validate_destination(name: str) -> None:
    if not re.fullmatch(r"finthesis_restore_[a-f0-9]{8,32}", name):
        raise FinThesisError(
            "Restore requires a fresh disposable database named finthesis_restore_<8..32 hex digits>; finthesis_test and production are forbidden."
        )


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


async def reference_audit(dsn: str, paths: ProjectPaths) -> dict[str, object]:
    async with testing_connection(dsn) as c:
        cur = await c.execute(
            "SELECT count(*) FROM historical_local_archives WHERE status='complete'"
        )
        row = await cur.fetchone()
        cur = await c.execute(
            "SELECT storage_root_key,relative_path FROM historical_local_archives WHERE status='complete' ORDER BY id LIMIT 1000"
        )
        selected = await cur.fetchall()
        from forge.historical.archives.storage.acquire import root_key
        from forge.historical.archives.storage.files import contained

        missing: list[str] = []
        foreign = 0
        for storage, relative in selected:
            if storage != root_key(paths.raw_dir):
                foreign += 1
            elif not contained(paths.raw_dir, relative).is_file():
                missing.append(relative)
        cur = await c.execute(
            """SELECT id,storage_path,manifest_path,result_report_path FROM historical_datasets ORDER BY id LIMIT 1000"""
        )
        datasets: list[dict[str, object]] = []
        for identity, storage, manifest, report in await cur.fetchall():
            datasets.append(
                {
                    "dataset_id": identity,
                    "storage_path": storage,
                    "manifest_path": manifest,
                    "report_path": report,
                    "verification": "References retained; dataset bytes are not part of this backup.",
                }
            )
        return {
            "complete_local_count": row[0] if row else 0,
            "sample_limit": 1000,
            "missing_sample_paths": missing,
            "other_storage_roots_in_sample": foreign,
            "datasets": datasets,
            "raw_and_dataset_bytes_included": False,
            "runs_included": False,
            "scope": "Reference existence sample, not full integrity certification.",
        }


def backup(
    dsn: str, paths: ProjectPaths, destination: Path, *, control: ProcessControl | None = None
) -> dict[str, object]:
    audit = asyncio.run(reference_audit(dsn, paths))
    destination = destination.expanduser().resolve()
    if (
        destination.is_relative_to(paths.config_dir.resolve())
        or destination.is_relative_to(paths.raw_dir.resolve())
        or destination.is_relative_to(paths.datasets_dir.resolve())
    ):
        raise FinThesisError(
            "Backup destination must be outside configuration, raw and dataset roots."
        )
    if destination.exists():
        raise FinThesisError("Backup destination must not already exist.")
    destination.mkdir(parents=True, mode=0o700)
    archive = destination / "registry.sqlite3"
    identity = snapshot(Path(dsn), archive, control)
    archive.chmod(0o600)
    copied: list[dict[str, object]] = []
    total = 0
    if paths.config_dir.exists():
        for index, path in enumerate(paths.config_dir.rglob("*.toml")):
            if index >= 10000:
                raise FinThesisError("Configuration snapshot exceeds 10000 TOML files.")
            if path.is_symlink() or not path.resolve().is_relative_to(paths.config_dir.resolve()):
                raise FinThesisError(
                    "Configuration symlinks outside the config root are not backed up."
                )
            total += path.stat().st_size
            if total > 64 * 1024 * 1024:
                raise FinThesisError("Configuration snapshot exceeds 64 MiB.")
            relative = path.relative_to(paths.config_dir)
            target = destination / "configuration" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            copied.append({"path": str(relative), "sha256": digest(target)})
    manifest = {
        "version": 2,
        "registry_id": identity,
        "status": "complete",
        "schemas": list(SCHEMAS),
        "registry_sha256": digest(archive),
        "configuration": copied,
        "artifact_references": audit,
        "secrets_included": False,
        "restore": "Only a new finthesis_restore_<hex> database; raw/dataset/run bytes must be retained separately.",
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "backup": str(destination),
        "manifest": str(destination / "manifest.json"),
        "artifact_references": audit,
    }


def restore(
    dsn: str, backup_root: Path, destination: str, *, control: ProcessControl | None = None
) -> dict[str, object]:
    validate_destination(destination)
    manifest_path = backup_root / "manifest.json"
    archive = backup_root / "registry.sqlite3"
    from forge.markets.models import array, obj, string

    manifest = obj(json.loads(manifest_path.read_text()))
    if (
        manifest.get("version") != 2
        or archive.is_symlink()
        or manifest_path.is_symlink()
        or manifest.get("schemas") != list(SCHEMAS)
        or any(os.path.lexists(str(archive) + suffix) for suffix in ("-wal", "-journal"))
        or manifest.get("status") != "complete"
        or digest(archive) != manifest.get("registry_sha256")
    ):
        raise FinThesisError("Backup manifest/archive validation failed.")
    for entry in array(manifest.get("configuration")):
        row = obj(entry)
        relative = Path(string(row.get("path")))
        candidate = backup_root / "configuration" / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or candidate.is_symlink()
            or not candidate.resolve().is_relative_to((backup_root / "configuration").resolve())
            or digest(candidate) != row.get("sha256")
        ):
            raise FinThesisError("Configuration snapshot integrity failed.")

    expected_database(dsn, testing=True)
    with closing(open_database(Path(dsn), mode="ro")) as selected:
        require_current(selected, True)
    target = Path(dsn).with_name(destination + ".sqlite3")
    if any(os.path.lexists(str(target) + suffix) for suffix in ("", "-wal", "-shm", "-journal")):
        raise FinThesisError("Restore destination already exists. Refusing any overwrite.")
    with TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / target.name
        identity = snapshot(archive, staged, control, renew=True)
        if identity != manifest.get("registry_id"):
            raise FinThesisError("Backup registry identity mismatch.")
        staged.chmod(0o600)
        try:
            os.link(staged, target)
        except FileExistsError:
            raise FinThesisError(
                "Restore destination already exists. Refusing any overwrite."
            ) from None
    return {
        "status": "restored",
        "database": destination,
        "configuration_snapshot": str(backup_root / "configuration"),
        "raw_and_dataset_bytes_restored": False,
        "configuration_activation": "Review/copy the verified snapshot explicitly; active workspace configuration was not overwritten.",
    }


def backup_before_update(source: Path, folder: Path, *, testing: bool) -> Path:
    """Copy a database that is waiting for migrations, and check the copy.

    ``backup`` above needs a current schema, so it cannot do this. Nothing in
    ``source`` is written. The copy keeps the identity and the old schema.
    """

    def facts(db: sqlite3.Connection) -> tuple[object, ...]:
        names = [
            str(row[0])
            for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' "
                "AND name NOT LIKE 'sqlite~_%' ESCAPE '~' ORDER BY name"
            )
        ]
        counts = tuple(
            (name, db.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]) for name in names
        )
        return str(identity_of(db, testing)), history(db), counts

    deadline = time.monotonic() + 600

    def progress(status: int, remaining: int, total: int) -> None:
        if time.monotonic() > deadline:
            raise FinThesisError("The backup took too long.")

    folder.mkdir(parents=True, mode=0o700)
    target = folder / source.name
    try:
        with (
            closing(open_database(source, mode="ro")) as src,
            closing(open_database(target, mode="rwc")) as dest,
        ):
            target.chmod(0o600)
            src.backup(dest, pages=1024, progress=progress)
            dest.execute("PRAGMA journal_mode=DELETE")
        with (
            closing(open_database(source, mode="ro")) as src,
            closing(open_database(target, mode="ro")) as copy,
        ):
            if (
                copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or copy.execute("PRAGMA foreign_key_check").fetchone()
                or facts(copy) != facts(src)
            ):
                raise FinThesisError("The backup does not match the database.")
    except (sqlite3.Error, OSError) as error:
        raise FinThesisError("The database could not be copied and checked.") from error
    return target
