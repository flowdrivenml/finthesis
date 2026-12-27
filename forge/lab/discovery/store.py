"""Two local SQLite files: a rebuildable catalogue cache and the user's library.

``catalogue.db`` holds GitHub and PyPI metadata and may be cleared at any time.
``library.db`` holds bookmarks, collections, star imports and popularity history,
with a snapshot of each kept repository so it survives a cleared cache. Neither
file is part of the research registry or shares its locks.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from forge.shared.database.sqlite import connect
from forge.shared.errors import FinThesisError

from .models import Decision, Reason, Repository

CACHE_VERSION = 1
LIBRARY_VERSION = 1
HISTORY_DAYS = 100
MAX_REPOSITORIES = 30_000
MAX_DOCUMENTS = 200

_CACHE = """
CREATE TABLE IF NOT EXISTS repository (
  id INTEGER PRIMARY KEY, data TEXT NOT NULL, first_seen TEXT NOT NULL,
  fetched_at REAL NOT NULL, release_at TEXT, unavailable INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS alias (
  repository_id INTEGER NOT NULL, full_name TEXT NOT NULL,
  PRIMARY KEY (repository_id, full_name));
CREATE TABLE IF NOT EXISTS category_match (
  category_id TEXT NOT NULL, repository_id INTEGER NOT NULL, reasons TEXT NOT NULL,
  PRIMARY KEY (category_id, repository_id));
CREATE TABLE IF NOT EXISTS emerging_match (
  category_id TEXT NOT NULL, repository_id INTEGER NOT NULL, reasons TEXT NOT NULL,
  PRIMARY KEY (category_id, repository_id));
CREATE TABLE IF NOT EXISTS learn_match (
  category_id TEXT NOT NULL, repository_id INTEGER NOT NULL, reasons TEXT NOT NULL,
  PRIMARY KEY (category_id, repository_id));
CREATE TABLE IF NOT EXISTS provenance (
  query TEXT NOT NULL, repository_id INTEGER NOT NULL,
  PRIMARY KEY (query, repository_id));
CREATE INDEX IF NOT EXISTS provenance_repository ON provenance (repository_id);
CREATE TABLE IF NOT EXISTS query_state (
  query TEXT PRIMARY KEY, fetched_at REAL NOT NULL, total INTEGER NOT NULL,
  returned INTEGER NOT NULL, incomplete INTEGER NOT NULL, etag TEXT, pages INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS document (
  repository_id INTEGER NOT NULL, kind TEXT NOT NULL, fetched_at REAL NOT NULL,
  body TEXT NOT NULL, PRIMARY KEY (repository_id, kind));
CREATE TABLE IF NOT EXISTS association (
  repository_id INTEGER NOT NULL, distribution TEXT NOT NULL, status TEXT NOT NULL,
  evidence TEXT NOT NULL, info TEXT NOT NULL, checked_at REAL NOT NULL,
  PRIMARY KEY (repository_id, distribution));
CREATE TABLE IF NOT EXISTS package_check (
  repository_id INTEGER PRIMARY KEY, checked_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS avatar (
  owner_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_LIBRARY = """
CREATE TABLE IF NOT EXISTS bookmark (repository_id INTEGER PRIMARY KEY, saved_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS collection (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('static','smart')),
  filters TEXT, pinned INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS member (
  collection_id TEXT NOT NULL REFERENCES collection(id) ON DELETE CASCADE,
  repository_id INTEGER NOT NULL, added_at TEXT NOT NULL,
  PRIMARY KEY (collection_id, repository_id));
CREATE TABLE IF NOT EXISTS following (
  specialization_id TEXT PRIMARY KEY, followed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decision (
  repository_id INTEGER PRIMARY KEY,
  decision TEXT NOT NULL CHECK (decision IN ('hidden','trading')), reason TEXT,
  name TEXT NOT NULL, description TEXT, decided_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reported (repository_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS trusted (
  repository_id INTEGER PRIMARY KEY, name TEXT NOT NULL, trusted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kept (repository_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS snapshot (
  repository_id INTEGER NOT NULL, day TEXT NOT NULL, stars INTEGER NOT NULL,
  forks INTEGER NOT NULL, PRIMARY KEY (repository_id, day));
CREATE TABLE IF NOT EXISTS star_user (username TEXT PRIMARY KEY, imported_at TEXT NOT NULL,
  truncated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS star (
  username TEXT NOT NULL REFERENCES star_user(username) ON DELETE CASCADE,
  repository_id INTEGER NOT NULL, PRIMARY KEY (username, repository_id));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def now_text() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def today() -> date:
    return datetime.now(UTC).date()


class Store:
    def __init__(self, data: Path, cache: Path) -> None:
        self.data = data
        self.cache_folder = cache
        self.cache_path = cache / "catalogue.db"
        self.library_path = data / "library.db"
        self._ready: set[Path] = set()

    def _prepare(self, path: Path, schema: str, version: int, disposable: bool) -> None:
        if path in self._ready and path.exists():
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(descriptor)
        db = connect(path, timeout=15)
        try:
            found = db.execute("PRAGMA user_version").fetchone()[0]
            if found > version:
                if not disposable:
                    raise FinThesisError(
                        "Your Discover library was written by a newer FinThesis. Update to open it."
                    )
                for (name,) in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall():
                    db.execute(f'DROP TABLE "{name}"')
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(schema)
            db.execute(f"PRAGMA user_version={version}")
            db.commit()
        finally:
            db.close()
        self._ready.add(path)

    @contextmanager
    def _open(self, path: Path) -> Generator[sqlite3.Connection]:
        db = connect(path, timeout=15)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=NORMAL")
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def cache(self) -> Generator[sqlite3.Connection]:
        self._prepare(self.cache_path, _CACHE, CACHE_VERSION, True)
        with self._open(self.cache_path) as db:
            yield db

    @contextmanager
    def library(self) -> Generator[sqlite3.Connection]:
        self._prepare(self.library_path, _LIBRARY, LIBRARY_VERSION, False)
        with self._open(self.library_path) as db:
            yield db

    @staticmethod
    def bump(db: sqlite3.Connection) -> None:
        db.execute(
            "INSERT INTO meta VALUES ('revision', '1') ON CONFLICT(key) "
            "DO UPDATE SET value = CAST(value AS INTEGER) + 1"
        )

    def revision(self) -> tuple[str, str]:
        query = "SELECT value FROM meta WHERE key='revision'"
        with self.cache() as cache, self.library() as library:
            first = cache.execute(query).fetchone()
            second = library.execute(query).fetchone()
        return (first[0] if first else "0"), (second[0] if second else "0")

    def meta(self, key: str) -> Any:
        with self.cache() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_meta(self, key: str, value: Any) -> None:
        with self.cache() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))

    # Repositories

    def upsert(
        self,
        db: sqlite3.Connection,
        repositories: Iterable[Repository],
        *,
        at: float,
    ) -> None:
        """Insert or update by stable identifier and remember former names."""
        stamp = now_text()
        for item in repositories:
            previous = db.execute("SELECT data FROM repository WHERE id=?", (item.id,)).fetchone()
            if previous:
                old = json.loads(previous[0]).get("full_name")
                if old and old != item.full_name:
                    db.execute("INSERT OR IGNORE INTO alias VALUES (?, ?)", (item.id, old))
            db.execute(
                "INSERT INTO repository (id, data, first_seen, fetched_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, "
                "fetched_at=excluded.fetched_at, unavailable=0",
                (item.id, item.model_dump_json(), stamp, at),
            )

    def record_history(self, repositories: Sequence[Repository]) -> None:
        """At most one popularity snapshot per repository per day."""
        day = today().isoformat()
        horizon = (today() - timedelta(days=HISTORY_DAYS)).isoformat()
        with self.library() as db:
            db.executemany(
                "INSERT OR REPLACE INTO snapshot VALUES (?, ?, ?, ?)",
                [(item.id, day, item.stars, item.forks) for item in repositories],
            )
            db.execute("DELETE FROM snapshot WHERE day < ?", (horizon,))
            kept = {row[0] for row in db.execute("SELECT repository_id FROM kept")}
            db.executemany(
                "UPDATE kept SET data=? WHERE repository_id=?",
                [(item.model_dump_json(), item.id) for item in repositories if item.id in kept],
            )
            self.bump(db)

    def growth(self) -> dict[int, dict[int, tuple[int, int]]]:
        """``{days: {repository: (change, earlier stars)}}`` for covered intervals only.

        A change needs a snapshot taken between ``days`` and ``days + 3`` days
        before the latest one. Nothing is interpolated or extrapolated.
        """
        with self.library() as db:
            rows = db.execute(
                "SELECT repository_id, day, stars FROM snapshot ORDER BY repository_id, day"
            ).fetchall()
        history: dict[int, list[tuple[date, int]]] = {}
        for identity, day, stars in rows:
            history.setdefault(identity, []).append((date.fromisoformat(day), stars))
        result: dict[int, dict[int, tuple[int, int]]] = {7: {}, 30: {}}
        recent = today() - timedelta(days=3)
        for identity, points in history.items():
            latest_day, latest = points[-1]
            if latest_day < recent:
                continue
            for days in result:
                newest = latest_day - timedelta(days=days)
                oldest = newest - timedelta(days=3)
                baseline = next(
                    (stars for day, stars in reversed(points) if oldest <= day <= newest), None
                )
                if baseline is not None:
                    result[days][identity] = (latest - baseline, baseline)
        return result

    def history(self, identity: int) -> list[tuple[str, int]]:
        with self.library() as db:
            return db.execute(
                "SELECT day, stars FROM snapshot WHERE repository_id=? ORDER BY day", (identity,)
            ).fetchall()

    def keep(self, identity: int) -> None:
        """Copy a repository into the library so a cleared cache cannot lose it."""
        with self.cache() as db:
            row = db.execute("SELECT data FROM repository WHERE id=?", (identity,)).fetchone()
        with self.library() as db:
            if row:
                db.execute("INSERT OR REPLACE INTO kept VALUES (?, ?)", (identity, row[0]))
            elif not db.execute("SELECT 1 FROM kept WHERE repository_id=?", (identity,)).fetchone():
                raise FinThesisError("This repository is not in the local catalogue.")

    def restore_kept(self) -> None:
        with self.library() as db:
            kept = db.execute("SELECT repository_id, data FROM kept").fetchall()
        if not kept:
            return
        with self.cache() as db:
            present = {row[0] for row in db.execute("SELECT id FROM repository")}
            missing = [(i, data, now_text(), 0.0) for i, data in kept if i not in present]
            if missing:
                db.executemany(
                    "INSERT INTO repository (id, data, first_seen, fetched_at) VALUES (?,?,?,?)",
                    missing,
                )
                self.bump(db)

    def prune(self, db: sqlite3.Connection) -> None:
        """Bound the cache: drop the least recently fetched unmatched repositories."""
        count = db.execute("SELECT count(*) FROM repository").fetchone()[0]
        if count > MAX_REPOSITORIES:
            db.execute(
                "DELETE FROM repository WHERE id IN (SELECT id FROM repository WHERE id NOT IN "
                "(SELECT repository_id FROM category_match UNION "
                "SELECT repository_id FROM emerging_match UNION "
                "SELECT repository_id FROM learn_match) ORDER BY fetched_at LIMIT ?)",
                (count - MAX_REPOSITORIES,),
            )
            for table in ("alias", "provenance", "document", "association", "package_check"):
                db.execute(
                    f"DELETE FROM {table} WHERE repository_id NOT IN (SELECT id FROM repository)"
                )
        db.execute(
            "DELETE FROM document WHERE rowid NOT IN "
            "(SELECT rowid FROM document ORDER BY fetched_at DESC LIMIT ?)",
            (MAX_DOCUMENTS,),
        )

    def clear_cache(self) -> None:
        with self.cache() as db:
            for table in (
                "repository",
                "alias",
                "category_match",
                "emerging_match",
                "learn_match",
                "provenance",
                "query_state",
                "document",
                "association",
                "package_check",
                "avatar",
            ):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM meta WHERE key != 'revision'")
            self.bump(db)
        self.restore_kept()

    # Library

    def set_bookmark(self, identity: int, saved: bool) -> None:
        if saved:
            self.keep(identity)
        with self.library() as db:
            if saved:
                db.execute("INSERT OR IGNORE INTO bookmark VALUES (?, ?)", (identity, now_text()))
            else:
                db.execute("DELETE FROM bookmark WHERE repository_id=?", (identity,))
            self.bump(db)

    def following(self) -> list[str]:
        with self.library() as db:
            return [
                row[0]
                for row in db.execute(
                    "SELECT specialization_id FROM following ORDER BY followed_at, rowid"
                )
            ]

    def set_following(self, identity: str, following: bool) -> None:
        with self.library() as db:
            if following:
                db.execute("INSERT OR IGNORE INTO following VALUES (?, ?)", (identity, now_text()))
            else:
                db.execute("DELETE FROM following WHERE specialization_id=?", (identity,))
            self.bump(db)

    def decisions(self) -> dict[int, Decision]:
        with self.library() as db:
            return dict(db.execute("SELECT repository_id, decision FROM decision"))

    def decide(
        self,
        identity: int,
        decision: Decision,
        *,
        reason: Reason | None,
        name: str,
        description: str | None,
    ) -> None:
        """The reader's own judgement. It keeps its date until the decision changes."""
        with self.library() as db:
            db.execute(
                "INSERT INTO decision VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(repository_id) DO UPDATE SET decision=excluded.decision, "
                "reason=excluded.reason, name=excluded.name, "
                "description=excluded.description, decided_at="
                "CASE WHEN decision=excluded.decision THEN decided_at ELSE excluded.decided_at END",
                (identity, decision, reason, name, description, now_text()),
            )
            self.bump(db)

    def undecide(self, identity: int) -> None:
        with self.library() as db:
            db.execute("DELETE FROM decision WHERE repository_id=?", (identity,))
            self.bump(db)

    def hide_reported(self, identity: int, name: str, description: str) -> None:
        """Once only: a repository the reader restored is left alone."""
        with self.library() as db:
            if db.execute("INSERT OR IGNORE INTO reported VALUES (?)", (identity,)).rowcount:
                db.execute(
                    "INSERT OR IGNORE INTO decision VALUES (?, 'hidden', NULL, ?, ?, ?)",
                    (identity, name, description, now_text()),
                )
                self.bump(db)

    def trusted(self) -> set[int]:
        with self.library() as db:
            return {row[0] for row in db.execute("SELECT repository_id FROM trusted")}

    def set_trusted(self, identity: int, trusted: bool, *, name: str) -> None:
        """The reader's own choice. It outlives a cleared cache."""
        with self.library() as db:
            if trusted:
                db.execute(
                    "INSERT OR IGNORE INTO trusted VALUES (?, ?, ?)", (identity, name, now_text())
                )
            else:
                db.execute("DELETE FROM trusted WHERE repository_id=?", (identity,))
            self.bump(db)

    def hidden(self) -> list[tuple[int, str, str | None, Reason | None, str]]:
        with self.library() as db:
            return db.execute(
                "SELECT repository_id, name, description, reason, decided_at FROM decision "
                "WHERE decision='hidden' ORDER BY decided_at DESC, rowid DESC"
            ).fetchall()

    def create_collection(self, name: str, kind: str, filters: str | None) -> str:
        identity = str(uuid4())
        with self.library() as db:
            stamp = now_text()
            db.execute(
                "INSERT INTO collection VALUES (?, ?, ?, ?, 0, ?, ?)",
                (identity, name, kind, filters, stamp, stamp),
            )
            self.bump(db)
        return identity

    def update_collection(
        self,
        identity: str,
        *,
        name: str | None = None,
        filters: str | None = None,
        pinned: bool | None = None,
    ) -> None:
        with self.library() as db:
            row = db.execute("SELECT kind FROM collection WHERE id=?", (identity,)).fetchone()
            if not row:
                raise FinThesisError("This collection no longer exists.")
            if name is not None:
                db.execute("UPDATE collection SET name=? WHERE id=?", (name, identity))
            if filters is not None:
                if row[0] != "smart":
                    raise FinThesisError("Only smart collections have saved filters.")
                db.execute("UPDATE collection SET filters=? WHERE id=?", (filters, identity))
            if pinned is not None:
                db.execute("UPDATE collection SET pinned=? WHERE id=?", (int(pinned), identity))
            db.execute("UPDATE collection SET updated_at=? WHERE id=?", (now_text(), identity))
            self.bump(db)

    def duplicate_collection(self, identity: str, name: str) -> str:
        copy = str(uuid4())
        with self.library() as db:
            stamp = now_text()
            added = db.execute(
                "INSERT INTO collection SELECT ?, ?, kind, filters, 0, ?, ? FROM collection "
                "WHERE id=?",
                (copy, name, stamp, stamp, identity),
            ).rowcount
            if not added:
                raise FinThesisError("This collection no longer exists.")
            db.execute(
                "INSERT INTO member SELECT ?, repository_id, added_at FROM member "
                "WHERE collection_id=?",
                (copy, identity),
            )
            self.bump(db)
        return copy

    def delete_collection(self, identity: str) -> None:
        with self.library() as db:
            db.execute("DELETE FROM collection WHERE id=?", (identity,))
            self.bump(db)

    def set_member(self, collection: str, repository: int, member: bool) -> None:
        if member:
            self.keep(repository)
        with self.library() as db:
            row = db.execute("SELECT kind FROM collection WHERE id=?", (collection,)).fetchone()
            if not row or row[0] != "static":
                raise FinThesisError("Choose an existing static collection.")
            if member:
                db.execute(
                    "INSERT OR IGNORE INTO member VALUES (?, ?, ?)",
                    (collection, repository, now_text()),
                )
            else:
                db.execute(
                    "DELETE FROM member WHERE collection_id=? AND repository_id=?",
                    (collection, repository),
                )
            self.bump(db)

    def save_stars(
        self, username: str, repositories: Sequence[Repository], truncated: bool
    ) -> None:
        """Replace one account's imported list. Local bookmarks are untouched."""
        with self.library() as db:
            db.execute("DELETE FROM star_user WHERE username=?", (username,))
            db.execute(
                "INSERT INTO star_user VALUES (?, ?, ?)", (username, now_text(), int(truncated))
            )
            db.executemany(
                "INSERT OR IGNORE INTO star VALUES (?, ?)",
                [(username, item.id) for item in repositories],
            )
            db.executemany(
                "INSERT OR REPLACE INTO kept VALUES (?, ?)",
                [(item.id, item.model_dump_json()) for item in repositories],
            )
            self.bump(db)

    def remove_stars(self, username: str) -> None:
        with self.library() as db:
            db.execute("DELETE FROM star_user WHERE username=?", (username,))
            self.bump(db)
