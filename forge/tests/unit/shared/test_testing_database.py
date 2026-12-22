"""Exercise the actual embedded registry through independent async connections."""

import asyncio
import sqlite3
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from forge.shared.database.connection import DatabaseError, pinned_registry
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.testing import testing_connection as connect


@pytest.fixture
def dsn(tmp_path: Path) -> str:
    path = str(tmp_path / "finthesis_test.sqlite3")
    migrate_testing_database(dsn=path)
    return path


@pytest.mark.asyncio
async def test_exact_and_immutable(dsn: str) -> None:
    with pinned_registry(str(uuid4())), pytest.raises(DatabaseError):
        async with connect(dsn):
            pytest.fail("unverified registry")
    async with connect(dsn) as c:
        await c.execute(
            "CREATE TABLE sample(amount DECIMAL_TEXT COLLATE exact_decimal,ns INTEGER, data JSON_TEXT, body BLOB)"
        )
        values = (
            Decimal("99999999999999999.00000000000000000000007"),
            1700000000000000123,
            {"ids": [1, None]},
            bytes(range(256)),
        )
        await c.execute("INSERT INTO sample VALUES (?,?,?,?)", values)
        assert await (await c.execute("SELECT * FROM sample")).fetchone() == values
        project = uuid4()
        insert = "INSERT INTO research_projects(project_id) VALUES (?)"
        with pytest.raises(RuntimeError):
            async with c.transaction():
                await c.execute(insert, (project,))
                raise RuntimeError
        assert await (await c.execute("SELECT * FROM research_projects")).fetchone() is None
        await c.execute(insert, (project,))
        for sql in (
            insert,
            "DELETE FROM research_projects WHERE project_id=?",
            "UPDATE research_projects SET project_id=?",
            "INSERT OR REPLACE INTO research_projects(project_id) VALUES (?)",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                await c.execute(sql, (project,))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            await c.execute(
                "INSERT INTO research_results(result_id,project_id,run_id,payload,digest) VALUES (?,?,?,?,sha256_hex(?))",
                (uuid4(), uuid4(), uuid4(), b"a", b"a"),
            )


@pytest.mark.asyncio
async def test_concurrent_transition(dsn: str) -> None:
    async with connect(dsn) as first, connect(dsn) as second:
        await first.execute("CREATE TABLE job(state TEXT)")
        await first.execute("INSERT INTO job VALUES ('pending')")

        async def claim() -> int:
            async with second.transaction():
                return (
                    await second.execute("UPDATE job SET state='second' WHERE state='pending'")
                ).rowcount

        async with first.transaction():
            await first.execute("UPDATE job SET state='first' WHERE state='pending'")
            assert await (await second.execute("SELECT state FROM job")).fetchone() == ("pending",)
            task = asyncio.create_task(claim())
            await asyncio.sleep(0.02)
            assert not task.done()
        assert await task == 0
        assert await (await second.execute("SELECT state FROM job")).fetchone() == ("first",)


@pytest.mark.asyncio
async def test_nested_readonly_preserves_outer_transaction(dsn: str) -> None:
    async with connect(dsn) as db, db.transaction():
        async with db.transaction(readonly=True):
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                await db.execute("DELETE FROM research_projects")
        await db.execute("INSERT INTO research_projects(project_id) VALUES (?)", (uuid4(),))


def test_concurrent_process_initialization(tmp_path: Path) -> None:
    import subprocess
    import sys

    from forge.shared.database.migrations import load_migrations

    dsn = str(tmp_path / "finthesis_test.sqlite3")
    pending = str(len(load_migrations()))
    script = """from forge.shared.database.migrations import migrate_testing_database
import sys
print(len(migrate_testing_database(dsn=sys.argv[1]).applied))"""
    children = [
        subprocess.Popen([sys.executable, "-c", script, dsn], stdout=subprocess.PIPE, text=True)
        for _ in range(4)
    ]
    results = [child.communicate(timeout=20)[0].strip() for child in children]
    assert all(child.returncode == 0 for child in children)
    assert sorted(results) == sorted(["0", "0", "0", pending])


def test_metadata_index_upgrade_preserves_registry_and_evidence(tmp_path: Path) -> None:
    from contextlib import closing

    from forge.historical.metadata.policy import NAMESPACE
    from forge.shared.database.migrations import load_migrations
    from forge.shared.database.sqlite import open_database

    baseline = load_migrations()[0]
    prior = tmp_path / "prior"
    prior.mkdir()
    (prior / baseline.name).write_text(baseline.sql)
    path = tmp_path / "finthesis_test.sqlite3"
    assert migrate_testing_database(prior, dsn=str(path)).applied == (1,)
    with closing(open_database(path)) as db:
        db.execute("""INSERT INTO catalog_instruments(exchange_id,instrument_type,market_category,symbol)
            VALUES((SELECT id FROM catalog_exchanges WHERE code='bybit'),'perpetual','linear','BTCUSDT')""")
        db.execute(
            """INSERT INTO historical_specification_evidence(namespace,instrument_id,fingerprint,definition)
            SELECT namespace,instrument_id,repeat('c',64),'{"tick_size":"0.100000000000000001"}'
            FROM historical_instrument_authority WHERE namespace=?""",
            (NAMESPACE,),
        )
        registry = db.execute("SELECT database_id FROM forge_meta_database_identity").fetchone()
        evidence = db.execute("SELECT * FROM historical_specification_evidence").fetchall()
        assert len(evidence) == 1
    assert migrate_testing_database(dsn=str(path)).applied == (2, 3, 4)
    assert migrate_testing_database(dsn=str(path)).already_applied == (1, 2, 3, 4)
    with closing(open_database(path, mode="ro")) as db:
        assert (
            db.execute("SELECT database_id FROM forge_meta_database_identity").fetchone()
            == registry
        )
        assert db.execute("SELECT * FROM historical_specification_evidence").fetchall() == evidence


def test_canonical_identity_upgrade_preserves_dependents_with_foreign_keys(
    tmp_path: Path,
) -> None:
    """Migration 0004 rebuild-preserves canonical registrations under FK enforcement."""
    from contextlib import closing

    from forge.shared.database.migrations import load_migrations
    from forge.shared.database.sqlite import open_database

    migrations = load_migrations()
    prior = tmp_path / "prior"
    prior.mkdir()
    for migration in migrations[:3]:
        (prior / migration.name).write_text(migration.sql, encoding="utf-8")
    path = tmp_path / "finthesis_test.sqlite3"
    assert migrate_testing_database(prior, dsn=str(path)).applied == (1, 2, 3)

    schema = (
        "funding_rate",
        1,
        "a" * 64,
        1,
        "Funding observations",
        "schema_version = 1\n",
        "b" * 64,
    )
    evidence = '{"operation":"normalize_custom","rows":2,"streams":["funding"]}'
    with closing(open_database(path)) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        exchange_id = db.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'").fetchone()[
            0
        ]
        instrument_id = db.execute(
            """INSERT INTO catalog_instruments(exchange_id,instrument_type,market_category,symbol)
               VALUES(?,?,?,?) RETURNING id""",
            (exchange_id, "perpetual", "linear", "BTCUSDT"),
        ).fetchone()[0]
        db.execute(
            """INSERT INTO canonical_schemas
               (id,version,fingerprint,document_version,description,definition,definition_sha256)
               VALUES (?,?,?,?,?,?,?)""",
            schema,
        )
        db.execute(
            """INSERT INTO canonical_recordings
               (id,exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
                format,container,member,header,delimiter,description)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                7,
                "bybit",
                instrument_id,
                "/tmp/raw-root",
                "recordings/funding.csv",
                "c" * 64,
                123,
                "csv",
                "plain",
                None,
                1,
                ",",
                "original recording",
            ),
        )
        db.execute(
            """INSERT INTO canonical_datasets
               (id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
                profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
                instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
                storage_root,manifest_path,manifest_sha256,integrity_status,engine_job_id,
                engine_dataset_id,status,evidence)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                11,
                schema[0],
                schema[1],
                schema[2],
                "bybit.perpetual.linear.funding_rate",
                "d" * 64,
                "custom",
                instrument_id,
                exchange_id,
                "bybit.perpetual.linear.BTCUSDT.funding_rate",
                "local",
                100,
                200,
                2,
                1,
                "/tmp/dataset-root",
                "/tmp/dataset-root/manifest.json",
                "e" * 64,
                "ok",
                3,
                "5",
                "complete",
                evidence,
            ),
        )
        db.execute(
            """INSERT INTO canonical_dataset_files
               (id,dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
                start_timestamp_ns,end_timestamp_ns)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (21, 11, "data/part-000000.parquet", "f" * 64, 456, 2, 1, 100, 200),
        )
        db.execute(
            """INSERT INTO canonical_dataset_inputs(dataset_id,recording_id,input_sha256)
               VALUES (?,?,?)""",
            (11, 7, "c" * 64),
        )
        before = {
            "schemas": db.execute("SELECT * FROM canonical_schemas").fetchall(),
            "recordings": db.execute("SELECT * FROM canonical_recordings").fetchall(),
            "datasets": db.execute("SELECT * FROM canonical_datasets").fetchall(),
            "files": db.execute("SELECT * FROM canonical_dataset_files").fetchall(),
            "inputs": db.execute("SELECT * FROM canonical_dataset_inputs").fetchall(),
        }
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    result = migrate_testing_database(dsn=str(path))
    assert result.applied == (4,)
    assert result.already_applied == (1, 2, 3)

    with closing(open_database(path, mode="ro")) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert db.execute("SELECT * FROM canonical_schemas").fetchall() == before["schemas"]
        recordings = db.execute("SELECT * FROM canonical_recordings").fetchall()
        assert len(recordings) == 1
        assert recordings[0][0] == 7
        assert recordings[0][1] == "bybit"
        assert recordings[0][3:13] == before["recordings"][0][3:13]
        assert recordings[0][13] is None
        assert recordings[0][14] == before["recordings"][0][13]
        datasets = db.execute("SELECT * FROM canonical_datasets").fetchall()
        assert len(datasets) == 1
        dataset = datasets[0]
        assert dataset[0] == 11
        assert dataset[1:19] == before["datasets"][0][1:19]
        assert dataset[19] == "normalize"
        assert dataset[20:23] == before["datasets"][0][19:22]
        assert dataset[23] == before["datasets"][0][22]
        assert dataset[23] == {
            "operation": "normalize_custom",
            "rows": 2,
            "streams": ["funding"],
        }
        assert dataset[24] == before["datasets"][0][23]
        files = db.execute("SELECT * FROM canonical_dataset_files").fetchall()
        assert files == before["files"]
        inputs = db.execute("SELECT * FROM canonical_dataset_inputs").fetchall()
        assert inputs == before["inputs"]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        file_fks = db.execute("PRAGMA foreign_key_list(canonical_dataset_files)").fetchall()
        assert any(row[2] == "canonical_datasets" and row[6] == "CASCADE" for row in file_fks)
        input_fks = db.execute("PRAGMA foreign_key_list(canonical_dataset_inputs)").fetchall()
        assert {(row[2], row[6]) for row in input_fks} == {
            ("canonical_datasets", "CASCADE"),
            ("canonical_recordings", "NO ACTION"),
        }
        assert db.execute("SELECT COUNT(*) FROM canonical_publication_files").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM canonical_publications").fetchone() == (1,)
        assert db.execute(
            "SELECT dataset_id,recording_id,input_sha256 FROM canonical_dataset_inputs"
        ).fetchall() == [(11, 7, "c" * 64)]


def test_superseded_0004_checksum_remains_compatible(tmp_path: Path) -> None:
    from contextlib import closing

    from forge.shared.database.migrations import (
        SUPERSEDED_MIGRATION_CHECKSUMS,
        require_current,
    )
    from forge.shared.database.sqlite import open_database

    path = tmp_path / "finthesis_test.sqlite3"
    migrate_testing_database(dsn=str(path))
    old_checksum = next(iter(SUPERSEDED_MIGRATION_CHECKSUMS[(4, "0004_recording_identity.sql")]))
    with closing(open_database(path)) as db:
        db.execute(
            "UPDATE forge_meta_schema_migrations SET checksum=? WHERE stream='core' AND version=4",
            (old_checksum,),
        )
    assert migrate_testing_database(dsn=str(path)).applied == ()
    assert migrate_testing_database(dsn=str(path)).already_applied == (1, 2, 3, 4)
    with closing(open_database(path, mode="ro")) as db:
        require_current(db, True)


def test_fresh_database_initialization_includes_canonical_schema_objects(tmp_path: Path) -> None:
    from contextlib import closing

    from forge.shared.database.migrations import load_migrations
    from forge.shared.database.sqlite import open_database

    path = tmp_path / "finthesis_test.sqlite3"
    assert migrate_testing_database(dsn=str(path)).applied == tuple(
        migration.version for migration in load_migrations()
    )
    with closing(open_database(path, mode="ro")) as db:
        objects = {row[0] for row in db.execute("SELECT name FROM sqlite_schema")}
        assert {
            "canonical_schemas",
            "canonical_recordings",
            "canonical_datasets",
            "canonical_dataset_files",
            "canonical_dataset_inputs",
            "canonical_dataset_merge_inputs",
            "canonical_id_sequences",
            "canonical_publications",
            "canonical_publication_files",
            "dataset_publications_unified",
        } <= objects
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
