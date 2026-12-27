"""What has been seen. This is history, not a cache: first-seen times cannot be fetched again."""

import json
import os
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import Connection

from forge.shared.database.sqlite import connect
from forge.shared.errors import FinThesisError

from .models import Found, Item

_SCHEMA = """
CREATE TABLE IF NOT EXISTS item (
  source TEXT NOT NULL, source_id TEXT NOT NULL, published_at TEXT NOT NULL,
  first_seen_at TEXT NOT NULL, type TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL,
  markets TEXT NOT NULL, source_type TEXT NOT NULL, backfilled INTEGER NOT NULL,
  new_title TEXT NOT NULL DEFAULT '', changed_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (source, source_id));
CREATE INDEX IF NOT EXISTS item_newest ON item (published_at DESC);
CREATE TRIGGER IF NOT EXISTS item_first_seen BEFORE UPDATE OF first_seen_at ON item
  BEGIN SELECT RAISE(ABORT, 'first_seen_at never changes'); END;
CREATE TABLE IF NOT EXISTS state (
  source TEXT PRIMARY KEY, succeeded_at REAL, watching_since REAL, tried_at REAL NOT NULL,
  error TEXT NOT NULL, failures INTEGER NOT NULL, retry_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS validator (url TEXT PRIMARY KEY, etag TEXT, modified TEXT);
CREATE TABLE IF NOT EXISTS gap (source TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL);
CREATE TABLE IF NOT EXISTS follow (
  project TEXT NOT NULL, market TEXT NOT NULL, PRIMARY KEY (project, market));
CREATE TABLE IF NOT EXISTS setting (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS note (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feed (
  id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT UNIQUE NOT NULL, name TEXT NOT NULL);
"""
_COLUMNS = (
    "source, source_id, published_at, first_seen_at, type, title, url, markets, "
    "source_type, backfilled, new_title, changed_at"
)


@dataclass(frozen=True)
class State:
    succeeded_at: float | None = None
    watching_since: float | None = None
    tried_at: float = 0.0
    error: str = ""
    failures: int = 0
    retry_at: float = 0.0


class Store:
    def __init__(self, data: Path) -> None:
        self.path = data / "news.db"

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

    def setting(self, key: str, default: bool) -> bool:
        if not self.path.exists():
            return default
        with self._open() as db:
            row = db.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
        return bool(row[0]) if row else default

    def set(self, key: str, value: bool) -> None:
        with self._open() as db:
            db.execute(
                "INSERT INTO setting VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=?",
                (key, value, value),
            )

    def text(self, key: str) -> str:
        if not self.path.exists():
            return ""
        with self._open() as db:
            row = db.execute("SELECT value FROM note WHERE key=?", (key,)).fetchone()
        return row[0] if row else ""

    def write(self, key: str, value: str) -> None:
        with self._open() as db:
            if value:
                db.execute("INSERT OR REPLACE INTO note VALUES (?, ?)", (key, value))
            else:
                db.execute("DELETE FROM note WHERE key=?", (key,))

    def add(self, source: str, found: list[Found], *, seen_at: str, watching_since: str) -> int:
        """New items are added; a known one only records a changed title."""
        added = 0
        with self._open() as db:
            for item in found:
                old = db.execute(
                    "SELECT title, new_title FROM item WHERE source=? AND source_id=?",
                    (source, item.source_id),
                ).fetchone()
                if old is None:
                    db.execute(
                        f"INSERT INTO item ({_COLUMNS}) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '')",
                        (
                            source,
                            item.source_id,
                            item.published_at,
                            seen_at,
                            item.type,
                            item.title,
                            item.url,
                            json.dumps(item.markets),
                            item.source_type,
                            item.published_at < watching_since,
                        ),
                    )
                    added += 1
                    continue
                if item.title not in (old[0], old[1] or old[0]):
                    db.execute(
                        "UPDATE item SET new_title=?, changed_at=? WHERE source=? AND source_id=?",
                        (item.title, seen_at, source, item.source_id),
                    )
                if item.type != "Other":
                    db.execute(
                        "UPDATE item SET type=? WHERE source=? AND source_id=? AND type='Other'",
                        (item.type, source, item.source_id),
                    )
        return added

    def items(self, *, source: str = "", kind: str = "", text: str = "") -> list[Item]:
        if not self.path.exists():
            return []
        clauses, values = ["1"], list[str]()
        if source:
            clauses.append("source=?")
            values.append(source)
        if kind:
            clauses.append("type=?")
            values.append(kind)
        if text:
            clauses.append("instr(lower(title || ' ' || new_title), lower(?))")
            values.append(text)
        with self._open() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM item WHERE {' AND '.join(clauses)} "
                "ORDER BY published_at DESC, first_seen_at DESC",
                values,
            ).fetchall()
        names = _COLUMNS.split(", ")
        found: list[Item] = []
        for row in rows:
            data = dict(zip(names, row, strict=True))
            data["markets"] = json.loads(data["markets"])
            found.append(Item.model_validate(data))
        return found

    def markets(self) -> list[str]:
        return sorted({market for item in self.items() for market in item.markets})

    def state(self, source: str) -> State:
        if not self.path.exists():
            return State()
        with self._open() as db:
            row = db.execute(
                "SELECT succeeded_at, watching_since, tried_at, error, failures, retry_at "
                "FROM state WHERE source=?",
                (source,),
            ).fetchone()
        return State(*row) if row else State()

    def note(self, source: str, state: State, gap: tuple[float, float] | None = None) -> None:
        with self._open() as db:
            db.execute(
                "INSERT OR REPLACE INTO state VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    source,
                    state.succeeded_at,
                    state.watching_since,
                    state.tried_at,
                    state.error,
                    state.failures,
                    state.retry_at,
                ),
            )
            if gap:
                db.execute("INSERT INTO gap VALUES (?, ?, ?)", (source, *gap))

    def feeds(self) -> list[tuple[int, str, str]]:
        if not self.path.exists():
            return []
        with self._open() as db:
            return db.execute("SELECT id, url, name FROM feed ORDER BY id").fetchall()

    def add_feed(self, url: str, name: str, limit: int) -> None:
        with self._open() as db:
            if db.execute("SELECT count(*) FROM feed").fetchone()[0] >= limit:
                raise FinThesisError(f"Keep at most {limit} feeds.")
            db.execute("INSERT OR IGNORE INTO feed (url, name) VALUES (?, ?)", (url, name))

    def remove_feed(self, identity: int) -> None:
        with self._open() as db:
            db.execute("DELETE FROM feed WHERE id=?", (identity,))
            db.execute("DELETE FROM state WHERE source=?", (f"feed-{identity}",))

    def gap(self, source: str, start: float, end: float) -> None:
        with self._open() as db:
            db.execute("INSERT INTO gap VALUES (?, ?, ?)", (source, start, end))

    def gaps(self) -> list[tuple[str, float, float]]:
        with self._open() as db:
            return db.execute("SELECT * FROM gap ORDER BY start").fetchall()

    def validators(self, url: str) -> dict[str, str]:
        with self._open() as db:
            row = db.execute("SELECT etag, modified FROM validator WHERE url=?", (url,)).fetchone()
        headers = {"If-None-Match": row[0], "If-Modified-Since": row[1]} if row else {}
        return {name: value for name, value in headers.items() if value}

    def remember(self, url: str, headers: dict[str, str]) -> None:
        with self._open() as db:
            db.execute(
                "INSERT OR REPLACE INTO validator VALUES (?, ?, ?)",
                (url, headers.get("etag"), headers.get("last-modified")),
            )

    def follows(self) -> list[tuple[str, str]]:
        if not self.path.exists():
            return []
        with self._open() as db:
            return db.execute("SELECT project, market FROM follow ORDER BY market").fetchall()

    def follow(self, project: str, market: str, following: bool) -> None:
        with self._open() as db:
            if following:
                db.execute("INSERT OR IGNORE INTO follow VALUES (?, ?)", (project, market))
            else:
                db.execute("DELETE FROM follow WHERE project=? AND market=?", (project, market))
