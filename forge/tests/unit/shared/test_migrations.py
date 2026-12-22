"""Migration file and history validation without a database."""

import hashlib
from pathlib import Path

import pytest

from forge.shared.database.migrations import (
    SUPERSEDED_MIGRATION_CHECKSUMS,
    AppliedMigration,
    MigrationError,
    load_migrations,
    migrate_testing_database,
    validate_history,
)


def test_loads_ordered_sql_with_exact_byte_checksums(tmp_path: Path) -> None:
    second = b"SELECT 2;\n"
    first = b"SELECT 1;\n"
    (tmp_path / "0002_second.sql").write_bytes(second)
    (tmp_path / "0001_first.sql").write_bytes(first)

    migrations = load_migrations(tmp_path)

    assert tuple(item.version for item in migrations) == (1, 2)
    assert migrations[0].sql == first.decode("utf-8")
    assert migrations[0].checksum == hashlib.sha256(first).hexdigest()


@pytest.mark.parametrize(
    "names",
    [
        ("0002_gap.sql",),
        ("0001_first.sql", "0001_duplicate.sql"),
        ("invalid.sql",),
    ],
)
def test_rejects_ambiguous_migration_sequences(
    tmp_path: Path,
    names: tuple[str, ...],
) -> None:
    for name in names:
        (tmp_path / name).write_text("SELECT 1;", encoding="utf-8")

    with pytest.raises(MigrationError):
        load_migrations(tmp_path)


def test_rejects_changed_applied_sql(tmp_path: Path) -> None:
    source = tmp_path / "0001_first.sql"
    source.write_text("SELECT 1;", encoding="utf-8")
    original = load_migrations(tmp_path)[0]
    history = (AppliedMigration(original.version, original.name, original.checksum),)

    source.write_text("SELECT 2;", encoding="utf-8")

    with pytest.raises(MigrationError, match="history mismatch"):
        validate_history(load_migrations(tmp_path), history)


def test_accepts_an_unchanged_history_prefix(tmp_path: Path) -> None:
    (tmp_path / "0001_first.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "0002_second.sql").write_text("SELECT 2;", encoding="utf-8")
    migrations = load_migrations(tmp_path)
    first = migrations[0]

    validate_history(
        migrations,
        (AppliedMigration(first.version, first.name, first.checksum),),
    )


def test_rejects_history_missing_a_local_predecessor(tmp_path: Path) -> None:
    (tmp_path / "0001_first.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "0002_second.sql").write_text("SELECT 2;", encoding="utf-8")
    migrations = load_migrations(tmp_path)
    second = migrations[1]

    with pytest.raises(MigrationError, match="history mismatch"):
        validate_history(
            migrations,
            (AppliedMigration(second.version, second.name, second.checksum),),
        )


def test_requires_testing_connection_without_production_fallback(tmp_path: Path) -> None:
    production = tmp_path / "finthesis.sqlite3"
    with pytest.raises(MigrationError, match="finthesis_test"):
        migrate_testing_database(dsn=str(production))
    assert not production.exists()


def test_fresh_migration_rollback() -> None:
    from forge.scripts.verify_first_migration import main

    main()


def test_migration_cannot_commit_partial_schema(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    path = tmp_path / "finthesis_test.sqlite3"
    (tmp_path / "0001_invalid.sql").write_text(
        "CREATE TABLE partial(id INTEGER); COMMIT; SELECT * FROM absent;"
    )
    with pytest.raises(MigrationError):
        migrate_testing_database(tmp_path, dsn=str(path))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT name FROM sqlite_schema").fetchall() == []


def test_accepts_superseded_experimental_0004_checksum() -> None:
    migrations = load_migrations()
    original = migrations[3]
    superseded = SUPERSEDED_MIGRATION_CHECKSUMS[(4, "0004_recording_identity.sql")]
    assert original.checksum not in superseded
    history = tuple(
        AppliedMigration(
            migration.version,
            migration.name,
            next(iter(superseded)) if migration.version == 4 else migration.checksum,
        )
        for migration in migrations
    )
    validate_history(migrations, history)
