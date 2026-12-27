"""The downloaded papers: a cache that may be deleted and fetched again.

Saved, hidden, read status and notes will live in a separate library file.
"""

import os
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from sqlite3 import Connection

from forge.shared.database.sqlite import connect

from .models import Entry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS source (
  id TEXT PRIMARY KEY, succeeded_at REAL, tried_at REAL NOT NULL, error TEXT NOT NULL,
  received INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""


class Store:
    def __init__(self, cache: Path) -> None:
        self.path = cache / "papers.db"

    @contextmanager
    def _open(self) -> Generator[Connection]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600))
        db = connect(self.path, timeout=15)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)
            with db:
                yield db
        finally:
            db.close()

    def entries(self) -> list[Entry]:
        with self._open() as db:
            rows = db.execute("SELECT data FROM paper ORDER BY id").fetchall()
        return [Entry.model_validate_json(row[0]) for row in rows]

    def replace(self, entries: Iterable[Entry]) -> None:
        with self._open() as db:
            db.execute("DELETE FROM paper")
            db.executemany(
                "INSERT INTO paper (data) VALUES (?)",
                [(entry.model_dump_json(),) for entry in entries],
            )
            db.execute(
                "INSERT INTO meta VALUES ('generation', 1) "
                "ON CONFLICT(key) DO UPDATE SET value=value+1"
            )

    def generation(self) -> tuple[int, int]:
        """Changes when the papers do, including when the cache file is replaced."""
        with self._open() as db:
            row = db.execute("SELECT value FROM meta WHERE key='generation'").fetchone()
        return (self.path.stat().st_ino, row[0] if row else 0)

    def note(self, source: str, *, now: float, error: str, received: int) -> None:
        """A failure keeps the time of the last success."""
        with self._open() as db:
            db.execute(
                "INSERT INTO source VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "succeeded_at=coalesce(excluded.succeeded_at, succeeded_at), "
                "tried_at=excluded.tried_at, error=excluded.error, "
                "received=CASE WHEN excluded.error='' THEN excluded.received ELSE received END",
                (source, None if error else now, now, error, received),
            )

    def states(self) -> dict[str, tuple[float | None, float, str, int]]:
        with self._open() as db:
            rows = db.execute("SELECT * FROM source").fetchall()
        return {row[0]: (row[1], row[2], row[3], row[4]) for row in rows}
