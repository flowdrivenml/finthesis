"""The registry of the old storage: its identity and past runs, read and never written.

The file stays where it was. Nothing creates, changes or deletes it.
"""

import asyncio
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import NamedTuple

from forge.shared.database.connection import database_dsn
from forge.shared.database.sqlite import AsyncConnection, TupleRow, open_registry_file


class Run(NamedTuple):
    id: str
    action: str
    name: str
    state: str
    started: str


@asynccontextmanager
async def reading(root: Path, *, testing: bool) -> AsyncGenerator[AsyncConnection[TupleRow] | None]:
    """A read-only connection for past research results, or None without a registry."""
    path = Path(database_dsn(root, testing=testing))
    if not await asyncio.to_thread(path.is_file):
        yield None
        return
    async with open_registry_file(path, mode="ro") as connection:
        yield connection


def _rows(root: Path, testing: bool, query: str) -> list[tuple[object, ...]]:
    """Nothing, when there is no old registry or it cannot be read."""
    path = Path(database_dsn(root, testing=testing))
    if not path.is_file():
        return []
    try:
        db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []


def identity(root: Path, *, testing: bool) -> str | None:
    """What the Studio pages filed this computer's choices under, if there is one."""
    found = _rows(
        root, testing, "SELECT database_id FROM forge_meta_database_identity WHERE singleton"
    )
    return str(found[0][0]) if found else None


def scope(root: Path, *, testing: bool) -> str:
    """Keeps the editor settings filed where they were, registry or not."""
    return identity(root, testing=testing) or "files"


def runs(root: Path, *, testing: bool) -> list[Run]:
    found = _rows(
        root,
        testing,
        "SELECT run_id, operation || ' ' || action, COALESCE(recipe, ''), status, started_at "
        "FROM historical_execution_runs ORDER BY started_at DESC LIMIT 500",
    )
    return [Run(*(str(value) for value in row)) for row in found]
