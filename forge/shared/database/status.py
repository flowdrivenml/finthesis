"""Read-only inspection of the selected database migration state."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from forge.shared.database.connection import (
    DatabaseError,
    database_dsn,
    expected_database,
    is_testing,
)
from forge.shared.database.migrations import (
    MIGRATED_SCHEMAS,
    MigrationError,
    history,
    identity_of,
    load_migrations,
    missing_objects,
    validate_history,
)
from forge.shared.database.sqlite import open_database

REQUIRED_SCHEMAS = ("forge_meta", *MIGRATED_SCHEMAS)


@dataclass(frozen=True, slots=True)
class DatabaseStatus:
    """Verified database identity and migration state."""

    database: str
    initialized: bool
    database_id: str | None
    purpose: str | None
    applied: tuple[int, ...]
    pending: tuple[int, ...]
    missing_schemas: tuple[str, ...] = ()


InspectionStage = Literal["file", "identity", "registry", "history", "schemas"]


class DatabaseInspectionError(MigrationError):
    """Sanitized failure with observations established before the failing step."""

    def __init__(
        self,
        message: str,
        stage: InspectionStage,
        *,
        status: DatabaseStatus | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.status = status


def _cause(error: Exception) -> str:
    """Name the failure without echoing SQL, values or driver internals."""
    if isinstance(error, MigrationError | DatabaseError):
        return str(error)
    text = str(error).lower()
    if "locked" in text or "busy" in text:
        return "The registry is locked by another process; retry when it finishes."
    if "malformed" in text or "not a database" in text:
        return "The registry file is damaged or is not a SQLite database."
    if isinstance(error, OSError | sqlite3.OperationalError):
        return "The registry file is unavailable; check that it is readable."
    if isinstance(error, ValueError):
        return "The registry holds invalid identity or configuration values."
    return "Unexpected SQLite failure."


def inspect_database(
    *, project_root: Path | None = None, testing: bool | None = None
) -> DatabaseStatus:
    """Inspect the selected database in a bounded, read-only transaction."""
    testing = is_testing() if testing is None else testing
    try:
        dsn = database_dsn(project_root, testing=testing)
        name = expected_database(dsn, testing=testing)
    except DatabaseError as error:
        raise DatabaseInspectionError(str(error), "file") from None

    stage: InspectionStage = "file"
    status: DatabaseStatus | None = None
    try:
        migrations = load_migrations()
        status = DatabaseStatus(
            name, False, None, None, (), tuple(m.version for m in migrations), REQUIRED_SCHEMAS
        )
        if not Path(dsn).exists():
            return status
        with closing(open_database(Path(dsn), mode="ro")) as db:
            db.execute("BEGIN")
            stage = "registry"
            objects = {row[0] for row in db.execute("SELECT name FROM sqlite_schema")}
            if not objects:
                return status
            if not {"forge_meta_database_identity", "forge_meta_schema_migrations"} <= objects:
                raise DatabaseError("Incomplete migration metadata.")
            stage = "identity"
            identity = identity_of(db, testing)
            status = replace(
                status,
                initialized=True,
                database_id=str(identity),
                purpose="testing" if testing else "production",
            )
            stage = "history"
            applied = history(db)
            if not applied:
                raise MigrationError("Registry history is missing.")
            validate_history(migrations, applied)
            stage = "schemas"
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise DatabaseError("Registry contains inconsistent references.")
            return replace(
                status,
                applied=tuple(m.version for m in applied),
                pending=status.pending[len(applied) :],
                missing_schemas=missing_objects(db, migrations),
            )
    except (MigrationError, DatabaseError, sqlite3.Error, OSError, ValueError) as error:
        raise DatabaseInspectionError(
            f"SQLite registry inspection failed during {stage}. {_cause(error)} "
            "Nothing was repaired or changed.",
            stage,
            status=status if status and status.initialized else None,
        ) from error


def inspect_testing_database(*, project_root: Path | None = None) -> DatabaseStatus:
    return inspect_database(project_root=project_root, testing=True)


def require_initialized_production(project_root: Path) -> None:
    """Production initialization uses an explicitly migrated current registry."""
    result = inspect_database(project_root=project_root, testing=False)
    if not result.initialized or result.pending or result.missing_schemas:
        raise MigrationError(
            "Review ft database status --production and apply approved migrations "
            "with ft database migrate --production before initialization."
        )
