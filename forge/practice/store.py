"""One small SQLite file of the person's own, outside every checkout and registry.

SQLite rather than readable files: an answer is saved whole or not at all, a
second tab cannot save the same answer twice, and 100,000 answers stay quick.
Everything can still be written out as one readable file.

Answers are only ever added. Undo adds a row that says which one to leave out.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .errors import PracticeError

VERSION = 4
# Each step takes a file from the version before it. Never edit a shipped step.
_STEPS: dict[int, str] = {
    1: """
    CREATE TABLE answer (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        card TEXT NOT NULL, idea TEXT NOT NULL, turn INTEGER NOT NULL,
        at TEXT NOT NULL, day TEXT NOT NULL,
        response TEXT NOT NULL, correct INTEGER, gave_up INTEGER NOT NULL,
        rating TEXT NOT NULL,
        UNIQUE (card, turn)
    );
    CREATE TABLE undone (answer INTEGER PRIMARY KEY, at TEXT NOT NULL);
    CREATE TABLE attempt (
        card TEXT NOT NULL, turn INTEGER NOT NULL, at TEXT NOT NULL,
        response TEXT NOT NULL, correct INTEGER, gave_up INTEGER NOT NULL,
        PRIMARY KEY (card, turn)
    );
    CREATE TABLE schedule (card TEXT PRIMARY KEY, memory TEXT NOT NULL);
    CREATE TABLE idea (id TEXT PRIMARY KEY, data TEXT NOT NULL, added TEXT NOT NULL);
    CREATE TABLE event (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        idea TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
        at TEXT NOT NULL, day TEXT NOT NULL
    );
    CREATE TABLE merge (source TEXT PRIMARY KEY, target TEXT NOT NULL, at TEXT NOT NULL);
    CREATE TABLE plan (day TEXT PRIMARY KEY, cards TEXT NOT NULL);
    CREATE TABLE hand (day TEXT PRIMARY KEY);
    CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    2: """
    ALTER TABLE answer ADD COLUMN via TEXT NOT NULL DEFAULT ''
    """,
    3: """
    CREATE TABLE waiting (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        data TEXT NOT NULL, origin TEXT NOT NULL, at TEXT NOT NULL
    )
    """,
    4: """
    CREATE TABLE anki (card TEXT PRIMARY KEY, at TEXT NOT NULL)
    """,
}


def data_folder() -> Path:
    """The person's own FinThesis folder, the same place Discover keeps their things."""
    configured = os.environ.get("XDG_DATA_HOME")
    base = Path(configured).expanduser() if configured else Path.home() / ".local/share"
    return base / "finthesis" / "practice"


def _script(db: sqlite3.Connection, since: int) -> None:
    for version in range(since + 1, VERSION + 1):
        for statement in _STEPS[version].split(";"):
            if statement.strip():
                db.execute(statement)
    db.execute(f"PRAGMA user_version = {VERSION}")


class Store:
    def __init__(self, folder: Path | None = None) -> None:
        self.path = (folder or data_folder()) / "practice.sqlite"
        self._checked = False

    def exists(self) -> bool:
        return self.path.exists()

    def _create(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Made aside and put in place whole, so a half-made file cannot remain.
        with TemporaryDirectory(dir=self.path.parent) as temporary:
            new = Path(temporary) / self.path.name
            db = sqlite3.connect(new, isolation_level=None)
            try:
                db.execute("BEGIN")
                _script(db, 0)
                db.execute("COMMIT")
            finally:
                db.close()
            new.chmod(0o600)
            if not self.path.exists():
                os.replace(new, self.path)

    def _broken(self, error: Exception) -> PracticeError:
        return PracticeError(
            f"Your practice file cannot be read. It was not changed or replaced: {self.path}"
        )

    @contextmanager
    def open(self, *, write: bool = False) -> Generator[sqlite3.Connection]:
        """One transaction. A write is saved whole or not at all."""
        try:
            if not self.path.exists():
                self._create()
            if not self.path.stat().st_size:
                raise self._broken(ValueError("empty"))
            db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        except (OSError, sqlite3.Error) as error:
            raise PracticeError(f"Practice cannot save to {self.path.parent}.") from error
        try:
            try:
                if not self._checked:
                    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise self._broken(ValueError("check"))
                version = db.execute("PRAGMA user_version").fetchone()[0]
            except sqlite3.DatabaseError as error:
                raise self._broken(error) from error
            if version > VERSION:
                raise PracticeError(
                    "Your practice file was made by a newer FinThesis. It was not changed."
                )
            if version < 1:
                raise self._broken(ValueError("no version"))
            self._checked = True
            try:
                db.execute("BEGIN IMMEDIATE" if write or version < VERSION else "BEGIN")
                if version < VERSION:
                    _script(db, version)
                yield db
                db.execute("COMMIT")
            except sqlite3.Error as error:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise PracticeError(
                    "Nothing was saved. Check the free space on your disk and try again."
                ) from error
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        finally:
            db.close()
