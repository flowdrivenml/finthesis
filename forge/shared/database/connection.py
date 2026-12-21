"""Resolve and verify the database selected for a Forge operation."""

import sqlite3
from collections.abc import AsyncGenerator, Generator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import UUID

from forge.shared import compatibility
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.errors import FinThesisError
from forge.shared.paths import resolve_project_root

TEST_DATABASE_NAME = "finthesis_test"
_testing: ContextVar[bool] = ContextVar("database_testing", default=False)
_registry: ContextVar[str | None] = ContextVar("verified_registry", default=None)


class DatabaseError(FinThesisError):
    """Sanitized database selection or access failure."""


def is_testing() -> bool:
    return _testing.get()


@contextmanager
def database_environment(*, testing: bool) -> Generator[None]:
    """Keep the selection scoped to this operation and its async tasks."""
    token = _testing.set(testing)
    try:
        yield
    finally:
        _testing.reset(token)


@contextmanager
def pinned_registry(identity: str | None) -> Generator[None]:
    """Scope the expected UUID, or independently resolve an identity when unset."""
    token = _registry.set(identity)
    try:
        yield
    finally:
        _registry.reset(token)


def database_dsn(root: Path | None = None, *, testing: bool | None = None) -> str:
    testing = is_testing() if testing is None else testing
    name = TEST_DATABASE_NAME if testing else "finthesis"
    return str(compatibility.existing_name(registry_directory(root) / (name + ".sqlite3")))


def registry_directory(root: Path | None) -> Path:
    return resolve_project_root(root) / "data" / "database"


def expected_database(dsn: str, *, testing: bool) -> str:
    name = TEST_DATABASE_NAME if testing else "finthesis"
    path = Path(dsn)
    if (
        not path.is_absolute()
        or (
            path.name != name + ".sqlite3"
            and not (path.exists() and compatibility.registry_filename(path.name, testing=testing))
        )
        or path.is_symlink()
        or path.parent.is_symlink()
        or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1))
    ):
        raise DatabaseError(f"Expected a dedicated SQLite file named {name}.sqlite3.")
    return name


def verify_identity(row: TupleRow | None, *, testing: bool) -> UUID:
    purpose = "testing" if testing else "production"
    if row is None or not isinstance(row[0], UUID) or row[1] != purpose:
        raise DatabaseError(f"Forge database identity must contain a UUID and purpose {purpose}.")
    return row[0]


@asynccontextmanager
async def database_connection(
    dsn: str, *, testing: bool | None = None
) -> AsyncGenerator[AsyncConnection[TupleRow], None]:
    """Verify the actual database and retained identity before allowing registry access."""
    testing = is_testing() if testing is None else testing
    expected_database(dsn, testing=testing)
    from forge.shared.database.migrations import require_current
    from forge.shared.database.sqlite import open_registry_file

    try:
        async with open_registry_file(Path(dsn)) as connection:
            try:
                identity = await connection.run(require_current, connection.raw, testing)
            except ValueError as error:
                raise DatabaseError("Invalid SQLite registry metadata.") from error
            if (pinned := _registry.get()) is not None and str(identity) != pinned:
                raise DatabaseError(
                    "This operation requires the original verified database identity."
                )
            yield connection
    except sqlite3.Error as error:
        raise DatabaseError(
            "SQLite operation failed. Verify access and Forge migrations."
        ) from error


def database_purpose() -> str:
    return "testing" if is_testing() else "production"


def database_flag() -> str:
    return f"--{database_purpose()}"


async def registry_id(connection: AsyncConnection[TupleRow]) -> str:
    cursor = await connection.execute(
        "SELECT database_id, purpose FROM forge_meta_database_identity WHERE singleton"
    )
    return str(verify_identity(await cursor.fetchone(), testing=is_testing()))


async def selected_registry_id(root: Path) -> str:
    async with database_connection(database_dsn(root)) as connection:
        return await registry_id(connection)


def require_registry(evidence: Mapping[str, object], identity: str) -> None:
    """Validate retained identity without changing the original artifact."""
    purpose = evidence.get("environment")
    if (purpose is not None and purpose != database_purpose()) or evidence.get(
        "registry_id"
    ) != identity:
        raise DatabaseError("This operation requires the original verified database identity.")
