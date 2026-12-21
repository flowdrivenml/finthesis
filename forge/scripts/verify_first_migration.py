"""Verify batch rollback on the fresh test database, then apply core twice."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.shared.database.migrations import (
    MigrationError,
    load_migrations,
    migrate_testing_database,
)


def main() -> None:
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        path = directory / "marketforge_test.sqlite3"
        for migration in load_migrations():
            (directory / migration.name).write_text(migration.sql)
        (directory / f"{len(load_migrations()) + 1:04d}_failure.sql").write_text(
            "SELECT * FROM missing_table;"
        )
        try:
            migrate_testing_database(directory, dsn=str(path))
        except MigrationError as error:
            if not isinstance(
                error.__cause__, sqlite3.OperationalError
            ) or "missing_table" not in str(error.__cause__):
                raise
        else:
            raise RuntimeError("The invalid migration unexpectedly succeeded.")
        from contextlib import closing

        with closing(sqlite3.connect(path)) as db:
            if db.execute("SELECT name FROM sqlite_schema").fetchall():
                raise RuntimeError("Partial migration survived rollback.")
        first = migrate_testing_database(dsn=str(path))
        second = migrate_testing_database(dsn=str(path))
        if not first.applied or second.applied or second.already_applied != first.applied:
            raise RuntimeError("Migration history is inconsistent.")
        print("Verified rollback, initialization and repeated migration.")


if __name__ == "__main__":
    main()
