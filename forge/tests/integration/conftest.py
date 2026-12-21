"""Independent SQLite registries for each integration test."""

from collections.abc import AsyncIterator, Generator
from pathlib import Path

import pytest
import pytest_asyncio

from forge.shared.database.connection import database_environment
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.database.testing import testing_connection, testing_dsn

ROOT = Path(__file__).resolve().parents[3]


@pytest_asyncio.fixture
async def database() -> AsyncIterator[AsyncConnection[TupleRow]]:
    async with testing_connection(testing_dsn(ROOT)) as connection:
        async with connection.transaction(force_rollback=True):
            yield connection


@pytest.fixture(autouse=True)
def testing_environment() -> Generator[None]:
    """Direct service calls use the testing registry in integration tests."""
    with database_environment(testing=True):
        yield


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forge.shared.database import connection
    from forge.shared.database.migrations import migrate_database

    directory = tmp_path.parent / (tmp_path.name + "-registry")

    def isolated_directory(root: Path | None) -> Path:
        return directory

    monkeypatch.setattr(connection, "registry_directory", isolated_directory)
    migrate_database(testing=True)
