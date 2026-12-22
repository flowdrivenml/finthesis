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
