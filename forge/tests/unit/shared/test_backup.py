"""Restore destinations and snapshots never inherit production selection."""

from pathlib import Path

import pytest

from forge.shared.database.backup import backup, restore, validate_destination
from forge.shared.errors import FinThesisError


@pytest.mark.parametrize(
    "name",
    [
        "finthesis_test",
        "finthesis",
        "../finthesis_restore_12345678",
        "finthesis_restore_existing;DROP",
        "finthesis_restore_",
    ],
)
def test_restore_refuses_non_disposable_destination(name: str) -> None:
    with pytest.raises(FinThesisError):
        validate_destination(name)


def test_snapshot_and_disposable_restore(tmp_path: Path) -> None:
    from contextlib import closing
    from uuid import uuid4

    from forge.shared.database.migrations import migrate_testing_database, require_current
    from forge.shared.database.sqlite import open_database
    from forge.shared.paths import ProjectPaths

    path = tmp_path / "finthesis_test.sqlite3"
    dsn = str(path)
    migrate_testing_database(dsn=dsn)
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    paths.config_dir.mkdir(parents=True)
    (paths.config_dir / "test.toml").write_text("a=1")
    out = tmp_path / "backup"
    project = uuid4()
    with closing(open_database(path)) as db:
        original = require_current(db, True)
        db.execute("INSERT INTO research_projects(project_id) VALUES (?)", (str(project),))
        backup(dsn, paths, out)
    name = "finthesis_restore_abcdef12"
    restore(dsn, out, name)
    with closing(open_database(tmp_path / (name + ".sqlite3"))) as db:
        assert require_current(db, True) != original
        assert db.execute("SELECT project_id FROM research_projects").fetchone() == (project,)
    with pytest.raises(FinThesisError, match="already exists"):
        restore(dsn, out, name)
    (out / "configuration/test.toml").write_text("a=2")
    with pytest.raises(FinThesisError, match="integrity"):
        restore(dsn, out, name + "1")
    (out / "registry.sqlite3").write_bytes(b"damaged")
    with pytest.raises(FinThesisError, match="validation"):
        restore(dsn, out, name + "2")


def test_restore_checks_destination_before_reading_backup(tmp_path: Path) -> None:
    from forge.shared.database.backup import restore

    with pytest.raises(FinThesisError, match="fresh disposable"):
        restore("finthesis_test.sqlite3", tmp_path, "finthesis_test")
