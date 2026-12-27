"""What the reader saved, hid and wrote. It outlives the downloaded cache."""

import json
import os
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection
from typing import Literal

from forge.shared.database.sqlite import connect
from forge.shared.errors import FinThesisError

from .models import Entry, Paper

VERSION = 1
MAX_NOTE = 20_000
MAX_FEEDS = 30
MAX_FOLLOWS = 50

type PaperReading = Literal["to_read", "reading", "read"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS item (
  id INTEGER PRIMARY KEY, data TEXT NOT NULL,
  reading TEXT CHECK (reading IN ('to_read','reading','read')),
  note TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0, changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feed (
  id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS follow (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('author','search')),
  value TEXT NOT NULL, seen TEXT NOT NULL, UNIQUE (kind, value));
CREATE TABLE IF NOT EXISTS switch (source TEXT PRIMARY KEY, enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS key (
  key TEXT PRIMARY KEY, item INTEGER NOT NULL REFERENCES item(id) ON DELETE CASCADE);
"""


def keys(paper: Paper) -> list[str]:
    """Every name this paper is known by, the most lasting first."""
    values = [
        ("doi", paper.doi),
        ("arxiv", paper.arxiv_id),
        ("repec", paper.repec),
        ("nber", paper.nber),
    ]
    named = [f"{kind}:{value}" for kind, value in values if value]
    return named + [f"url:{link.url}" for link in paper.links]


class Item:
    def __init__(self, entry: Entry, reading: str | None, note: str, hidden: bool) -> None:
        self.entry = entry
        self.reading = reading
        self.note = note
        self.hidden = hidden


class Library:
    def __init__(self, data: Path) -> None:
        self.path = data / "library.db"

    @contextmanager
    def _open(self) -> Generator[Connection]:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600))
        db = connect(self.path, timeout=15)
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] > VERSION:
                raise FinThesisError(
                    "Your Papers library was written by a newer FinThesis. Update to open it."
                )
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(_SCHEMA)
            db.execute(f"PRAGMA user_version={VERSION}")
            with db:
                yield db
        finally:
            db.close()

    def feeds(self) -> list[tuple[int, str, str]]:
        if not self.path.exists():
            return []
        with self._open() as db:
            return db.execute("SELECT id, url, title FROM feed ORDER BY id").fetchall()

    def add_feed(self, url: str, title: str) -> None:
        with self._open() as db:
            if db.execute("SELECT count(*) FROM feed").fetchone()[0] >= MAX_FEEDS:
                raise FinThesisError(f"Keep at most {MAX_FEEDS} feeds.")
            db.execute("INSERT OR IGNORE INTO feed (url, title) VALUES (?, ?)", (url, title))

    def remove_feed(self, identity: int) -> None:
        with self._open() as db:
            db.execute("DELETE FROM feed WHERE id=?", (identity,))

    def follows(self) -> list[tuple[int, str, str, set[str]]]:
        """``(id, kind, value, the papers seen at the last visit)``."""
        if not self.path.exists():
            return []
        with self._open() as db:
            rows = db.execute("SELECT id, kind, value, seen FROM follow ORDER BY id").fetchall()
        return [(row[0], row[1], row[2], set(json.loads(row[3]))) for row in rows]

    def add_follow(self, kind: str, value: str, seen: list[str]) -> None:
        with self._open() as db:
            if db.execute("SELECT count(*) FROM follow").fetchone()[0] >= MAX_FOLLOWS:
                raise FinThesisError(f"Follow at most {MAX_FOLLOWS} authors and searches.")
            db.execute(
                "INSERT OR IGNORE INTO follow (kind, value, seen) VALUES (?, ?, ?)",
                (kind, value, json.dumps(seen)),
            )

    def saw(self, identity: int, seen: list[str]) -> None:
        with self._open() as db:
            db.execute("UPDATE follow SET seen=? WHERE id=?", (json.dumps(seen), identity))

    def remove_follow(self, identity: int) -> None:
        with self._open() as db:
            db.execute("DELETE FROM follow WHERE id=?", (identity,))

    def switches(self) -> dict[str, bool]:
        """Only the groups the reader changed."""
        if not self.path.exists():
            return {}
        with self._open() as db:
            return {s: bool(e) for s, e in db.execute("SELECT source, enabled FROM switch")}

    def switch(self, group: str, enabled: bool) -> None:
        with self._open() as db:
            db.execute("INSERT OR REPLACE INTO switch VALUES (?, ?)", (group, int(enabled)))

    def items(self) -> list[tuple[list[str], Item]]:
        if not self.path.exists():
            return []
        with self._open() as db:
            rows = db.execute(
                "SELECT id, data, reading, note, hidden FROM item ORDER BY changed_at"
            )
            found = rows.fetchall()
            names: dict[int, list[str]] = {}
            for key, item in db.execute("SELECT key, item FROM key"):
                names.setdefault(item, []).append(key)
        return [
            (
                names.get(row[0], []),
                Item(Entry.model_validate_json(row[1]), row[2], row[3], bool(row[4])),
            )
            for row in found
        ]

    def change(
        self,
        entry: Entry,
        *,
        reading: PaperReading | Literal["none"] | None = None,
        note: str | None = None,
        hidden: bool | None = None,
    ) -> None:
        """Only what is given changes. A row with nothing left to remember is removed."""
        names = keys(entry.paper)
        with self._open() as db:
            marks = ",".join("?" * len(names))
            rows = db.execute(f"SELECT DISTINCT item FROM key WHERE key IN ({marks})", names)
            old = [row[0] for row in rows.fetchall()]
            state: tuple[str | None, str, int] = (None, "", 0)
            # Records that turned out to be one paper keep what each remembered.
            for identity in old:
                row = db.execute(
                    "SELECT reading, note, hidden FROM item WHERE id=?", (identity,)
                ).fetchone()
                joined = "\n\n".join(dict.fromkeys(x for x in (state[1], row[1]) if x))
                state = (row[0] or state[0], joined, max(row[2], state[2]))
            after = (
                state[0] if reading is None else (None if reading == "none" else reading),
                state[1] if note is None else note[:MAX_NOTE],
                state[2] if hidden is None else int(hidden),
            )
            extra = [
                row[0]
                for identity in old
                for row in db.execute("SELECT key FROM key WHERE item=?", (identity,))
            ]
            for identity in old:
                db.execute("DELETE FROM item WHERE id=?", (identity,))
            if not any(after):
                return
            added = db.execute(
                "INSERT INTO item (data, reading, note, hidden, changed_at) VALUES (?, ?, ?, ?, ?)",
                (
                    entry.model_dump_json(),
                    *after,
                    datetime.now(UTC).isoformat(timespec="microseconds"),
                ),
            ).lastrowid
            db.executemany(
                "INSERT OR REPLACE INTO key VALUES (?, ?)",
                [(key, added) for key in dict.fromkeys([*names, *extra])],
            )
