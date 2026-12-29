"""Guard registry access for testing-only operations."""

from contextlib import AbstractAsyncContextManager
from pathlib import Path

from forge.shared.database.connection import (
    DatabaseError as TestingDatabaseError,
)
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
)
from forge.shared.database.sqlite import AsyncConnection, TupleRow

__all__ = ["TestingDatabaseError", "testing_connection", "testing_dsn"]


def testing_dsn(root: Path | None = None) -> str:
    return database_dsn(root, testing=True)


def testing_connection(dsn: str) -> AbstractAsyncContextManager[AsyncConnection[TupleRow]]:
    return database_connection(dsn, testing=True)
