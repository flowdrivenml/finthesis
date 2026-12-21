"""Workspace path, registry identity and migration guards."""

from contextlib import closing
from pathlib import Path

import pytest

from forge.shared.database.connection import (
    DatabaseError,
    database_dsn,
    database_environment,
    expected_database,
)
from forge.shared.database.migrations import MigrationError, migrate_database
from forge.shared.database.sqlite import open_database
from forge.shared.database.status import DatabaseInspectionError, inspect_database


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "engine").mkdir()
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    return tmp_path


@pytest.mark.parametrize("testing", [False, True])
def test_paths(root: Path, monkeypatch: pytest.MonkeyPatch, testing: bool) -> None:
    monkeypatch.delenv("FINTHESIS_PROJECT_ROOT", raising=False)
    monkeypatch.chdir(root / "engine")
    name = "finthesis_test" if testing else "finthesis"
    with database_environment(testing=testing):
        assert (
            database_dsn()
            == database_dsn(root)
            == str(root / "data/database" / (name + ".sqlite3"))
        )
        assert not inspect_database().initialized
        assert not Path(database_dsn()).exists()
        with pytest.raises(DatabaseError):
            expected_database(database_dsn(), testing=not testing)
    monkeypatch.chdir(root.parent)
    assert database_dsn(root, testing=testing).endswith(name + ".sqlite3")


@pytest.mark.parametrize("link", ["hard", "symbolic"])
def test_aliased_registry_rejected(root: Path, link: str) -> None:
    migrate_database(project_root=root, testing=False)
    testing = Path(database_dsn(root, testing=True))
    production = Path(database_dsn(root, testing=False))
    before = production.read_bytes()
    if link == "hard":
        testing.hardlink_to(production)
    else:
        testing.symlink_to(production)
    with pytest.raises(MigrationError):
        migrate_database(project_root=root, testing=True)
    assert production.read_bytes() == before


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE forge_meta_database_identity SET purpose='production'",
        "DELETE FROM forge_meta_database_identity",
        "UPDATE forge_meta_schema_migrations SET checksum=repeat('0',64)",
        "DROP TABLE forge_meta_schema_migrations",
        "DELETE FROM forge_meta_schema_migrations",
        "DROP TRIGGER immutable_research_projects_DELETE",
    ],
)
def test_damage_refused(root: Path, damage: str) -> None:
    migrate_database(project_root=root, testing=True)
    with closing(open_database(Path(database_dsn(root, testing=True)))) as db:
        db.execute(damage)
    with pytest.raises(MigrationError):
        migrate_database(project_root=root, testing=True)
    try:
        status = inspect_database(project_root=root, testing=True)
    except DatabaseInspectionError:
        return
    assert status.pending or status.missing_schemas


def test_independent_repeatable_initialization(root: Path) -> None:
    ids: set[str] = set()
    for testing in (True, False):
        first = migrate_database(project_root=root, testing=testing)
        status = inspect_database(project_root=root, testing=testing)
        repeat = migrate_database(project_root=root, testing=testing)
        assert not repeat.applied and repeat.already_applied == first.applied
        assert status == inspect_database(project_root=root, testing=testing)
        assert status.database_id and status.initialized
        ids.add(status.database_id)
    assert len(ids) == 2


@pytest.mark.parametrize("testing", [False, True])
def test_legacy_registry_reopens_in_place_and_refuses_a_split(root: Path, testing: bool) -> None:
    from forge.shared.errors import FinThesisError

    migrate_database(project_root=root, testing=testing)
    identity = inspect_database(project_root=root, testing=testing).database_id
    fresh = Path(database_dsn(root, testing=testing))
    old = fresh.with_name("marketforge_test.sqlite3" if testing else "marketforge.sqlite3")
    fresh.rename(old)
    original = old.read_bytes()
    assert database_dsn(root, testing=testing) == str(old)
    assert inspect_database(project_root=root, testing=testing).database_id == identity
    assert not fresh.exists()
    fresh.touch()
    with pytest.raises(FinThesisError, match="Both current and legacy"):
        database_dsn(root, testing=testing)
    assert old.read_bytes() == original
