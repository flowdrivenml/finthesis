"""Transactional core migrations for the explicitly selected database."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Final
from uuid import UUID, uuid4

from forge.shared.database.connection import (
    DatabaseError,
    database_dsn,
    expected_database,
    verify_identity,
)
from forge.shared.database.sqlite import open_database
from forge.shared.errors import FinThesisError

MIGRATED_SCHEMAS: Final = (
    "catalog",
    "historical",
    "ranking",
    "research",
)

# Experimental canonical-schema migration revisions that were applied before
# their data-preservation defect was corrected. Migration 0004 originally
# rebuilt canonical_datasets with DROP TABLE while canonical_dataset_files and
# canonical_dataset_inputs referenced it ON DELETE CASCADE, deleting those
# rows when foreign key enforcement was active. The corrected SQL preserves
# every dependent row. Registries that recorded the earlier experimental
# checksum remain compatible, but rows already deleted by the earlier revision
# cannot be reconstructed by migration and must be re-registered from retained
# Engine evidence and physical publications.
SUPERSEDED_MIGRATION_CHECKSUMS: Final[dict[tuple[int, str], frozenset[str]]] = {
    (4, "0004_recording_identity.sql"): frozenset(
        {
            "7e2f45e6ff17e14d2999247cd9dbce39dfe0b8564b7e8eebb0af1997d319a8c8",
        }
    ),
}


class MigrationError(FinThesisError):
    """Raised when migration input or database state is unsuitable."""


class NewerRegistryError(MigrationError):
    """Raised when the database holds migrations this installation does not have."""


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    checksum: str
    sql: str


@dataclass(frozen=True, slots=True)
class AppliedMigration:
    version: int
    name: str
    checksum: str


@dataclass(frozen=True, slots=True)
class MigrationResult:
    database: str
    applied: tuple[int, ...]
    already_applied: tuple[int, ...]


def load_migrations(directory: Path | None = None) -> tuple[Migration, ...]:
    """Read ordered SQL once so the checksum matches the executed content."""
    root = (
        files("forge.shared.database").joinpath("sql", "core") if directory is None else directory
    )

    if not root.is_dir():
        raise MigrationError("The core migration directory is missing.")

    migrations: list[Migration] = []

    for entry in root.iterdir():
        if not entry.is_file() or not entry.name.endswith(".sql"):
            continue

        match = re.fullmatch(
            r"([0-9]{4})_([a-z][a-z0-9_]*)\.sql",
            entry.name,
        )
        if match is None:
            raise MigrationError(f"Invalid migration filename: {entry.name}")

        content = entry.read_bytes()

        if not content.strip():
            raise MigrationError(f"Empty migration: {entry.name}")

        migrations.append(
            Migration(
                version=int(match.group(1)),
                name=entry.name,
                checksum=hashlib.sha256(content).hexdigest(),
                sql=content.decode("utf-8"),
            )
        )

    migrations.sort(key=lambda migration: migration.version)

    if not migrations:
        raise MigrationError("No core migrations were found.")

    versions = [migration.version for migration in migrations]

    if versions != list(range(1, len(migrations) + 1)):
        raise MigrationError("Migration versions must be unique and consecutive from 1.")

    return tuple(migrations)


def validate_history(
    migrations: tuple[Migration, ...],
    applied: tuple[AppliedMigration, ...],
) -> None:
    """Require applied history to match an unchanged prefix of local files."""
    if len(applied) > len(migrations):
        raise NewerRegistryError("Database history contains unavailable migrations.")

    for expected, recorded in zip(
        migrations[: len(applied)],
        applied,
        strict=True,
    ):
        superseded = SUPERSEDED_MIGRATION_CHECKSUMS.get(
            (expected.version, expected.name), frozenset()
        )
        if (
            recorded.version != expected.version
            or recorded.name != expected.name
            or (recorded.checksum != expected.checksum and recorded.checksum not in superseded)
        ):
            raise MigrationError(
                f"Migration history mismatch at version {recorded.version}. "
                "Restore the applied SQL file; add a new migration for changes."
            )


def execute_script(db: sqlite3.Connection, sql: str) -> None:
    """Only the migration runner may commit or roll back the batch."""

    def authorize(action: int, *_: object) -> int:
        if action in (
            sqlite3.SQLITE_TRANSACTION,
            sqlite3.SQLITE_SAVEPOINT,
            sqlite3.SQLITE_ATTACH,
            sqlite3.SQLITE_DETACH,
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    db.set_authorizer(authorize)
    try:
        execute_statements(db, sql)
    finally:
        db.set_authorizer(None)


def execute_statements(db: sqlite3.Connection, sql: str) -> None:
    # executescript would implicitly commit the enclosing transaction.
    start = 0
    for end, char in enumerate(sql, 1):
        if char == ";" and sqlite3.complete_statement(sql[start:end]):
            db.execute(sql[start:end])
            start = end
    if sql[start:].strip():
        db.execute(sql[start:])


def history(db: sqlite3.Connection) -> tuple[AppliedMigration, ...]:
    return tuple(
        AppliedMigration(*row)
        for row in db.execute(
            "SELECT version,name,checksum FROM forge_meta_schema_migrations WHERE stream='core' ORDER BY version"
        )
    )


def identity_of(db: sqlite3.Connection, testing: bool) -> UUID:
    rows = db.execute(
        "SELECT database_id,purpose,singleton FROM forge_meta_database_identity"
    ).fetchall()
    return verify_identity(rows[0] if len(rows) == 1 and rows[0][2] == 1 else None, testing=testing)


def missing_objects(db: sqlite3.Connection, migrations: tuple[Migration, ...]) -> tuple[str, ...]:
    required = {
        name
        for m in migrations
        for name in re.findall(r"CREATE (?:UNIQUE )?(?:TABLE|INDEX|VIEW|TRIGGER) (\w+)", m.sql)
    }
    return tuple(
        sorted(required - {row[0] for row in db.execute("SELECT name FROM sqlite_schema")})
    )


def require_current(db: sqlite3.Connection, testing: bool) -> UUID:
    identity = identity_of(db, testing)
    try:
        migrations = load_migrations()
        applied = history(db)
        validate_history(migrations, applied)
        if len(applied) != len(migrations) or missing_objects(db, migrations):
            raise DatabaseError("SQLite registry requires migration or repair.")
    except MigrationError as error:
        raise DatabaseError(str(error)) from error
    return identity


def migrate_database(
    directory: Path | None = None,
    *,
    testing: bool,
    dsn: str | None = None,
    project_root: Path | None = None,
) -> MigrationResult:
    """Apply the pending core batch atomically to the selected database."""
    purpose = "testing" if testing else "production"
    try:
        dsn = database_dsn(project_root, testing=testing) if dsn is None else dsn
        name = expected_database(dsn, testing=testing)
    except DatabaseError as error:
        raise MigrationError(str(error)) from None

    migrations = load_migrations(directory)
    bootstrap = (
        files("forge.shared.database").joinpath("sql", "bootstrap.sql").read_text(encoding="utf-8")
    )

    try:
        path = Path(dsn)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600, exist_ok=True)
        with closing(open_database(path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            objects = {row[0] for row in connection.execute("SELECT name FROM sqlite_schema")}
            if not objects:
                execute_script(connection, bootstrap)
                connection.execute(
                    "INSERT INTO forge_meta_database_identity(database_id,purpose) VALUES (?,?)",
                    (str(uuid4()), purpose),
                )
            elif not {"forge_meta_database_identity", "forge_meta_schema_migrations"} <= objects:
                raise MigrationError("Forge migration metadata is incomplete or missing.")
            identity_of(connection, testing)
            applied = history(connection)
            if objects and not applied:
                raise MigrationError("Incomplete registry history.")
            validate_history(migrations, applied)
            pending = migrations[len(applied) :]
            for migration in pending:
                execute_script(connection, migration.sql)
                connection.execute(
                    "INSERT INTO forge_meta_schema_migrations(stream,version,name,checksum) VALUES ('core',?,?,?)",
                    (migration.version, migration.name, migration.checksum),
                )
            if (
                missing_objects(connection, migrations)
                or connection.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise MigrationError("Incomplete or inconsistent registry.")
            connection.execute("COMMIT")
            if connection.execute("PRAGMA journal_mode=WAL").fetchone() != ("wal",):
                raise MigrationError("Could not enable SQLite WAL.")
        return MigrationResult(
            name, tuple(m.version for m in pending), tuple(m.version for m in applied)
        )
    except (DatabaseError, sqlite3.Error, OSError, ValueError) as error:
        raise MigrationError(
            f"SQLite could not complete the {purpose} migration transaction."
        ) from error


def migrate_testing_database(
    directory: Path | None = None,
    *,
    dsn: str | None = None,
    project_root: Path | None = None,
) -> MigrationResult:
    return migrate_database(directory, testing=True, dsn=dsn, project_root=project_root)
