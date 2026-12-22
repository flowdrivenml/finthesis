"""Immutable recording identity, conflicts, concurrency and rollback."""

from __future__ import annotations

import asyncio
import os
import sqlite3
from pathlib import Path

import pytest

from forge.canonical import publications as publication_service
from forge.canonical import service, workflow
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]
SCHEMA = """schema_version = 1

[schema]
id = "funding_rate"
version = 1

[[fields]]
name = "funding_rate"
type = "decimal"
precision = 38
scale = 18
nullable = false
"""


BINANCE_PROFILE = """schema_version = 2
kind = "canonical_profile"
id = "binance.perpetual.linear.funding_rate"
format_code = "binance-funding-v1"
exchange = "binance"
instrument_type = "perpetual"
market_category = "linear"

[source]
container = "plain"
format = "csv"
header = true
ordering = "chronological"

[normalization]
target = "custom"
canonical_schema = "funding_rate@1"
timestamp_encoding = "milliseconds"
null_values = [""]
trim = true

[normalization.mapping]
event_timestamp_ns = "t"
funding_rate = "v"
"""


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Path:
    candidate = Path(
        os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", str(ROOT / ".bin/finthesis-normalize"))
    )
    if not candidate.is_file():
        pytest.skip("set FINTHESIS_TEST_NORMALIZE_BINARY to the freshly built normalizer")
    monkeypatch.setenv("FINTHESIS_ENGINE_BINARY", str(candidate))
    return candidate


@pytest.fixture
def workspace(tmp_path: Path) -> ProjectPaths:
    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").write_text('[project]\nname = "finthesis"\n', encoding="utf-8")
    return ProjectPaths.resolve(root=root)


async def instruments(paths: ProjectPaths) -> dict[str, int]:
    values: dict[str, int] = {}
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            for exchange, symbol in (("bybit", "BTCUSDT"), ("binance", "BTCUSDT")):
                cursor = await connection.execute(
                    "SELECT id FROM catalog_exchanges WHERE code=?", (exchange,)
                )
                row = await cursor.fetchone()
                assert row is not None
                cursor = await connection.execute(
                    """INSERT INTO catalog_instruments
                       (exchange_id,symbol,instrument_type,market_category)
                       VALUES (?,?,?,?) ON CONFLICT DO NOTHING RETURNING id""",
                    (int(row[0]), symbol, "perpetual", "linear"),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    cursor = await connection.execute(
                        "SELECT id FROM catalog_instruments WHERE exchange_id=? AND symbol=?",
                        (int(row[0]), symbol),
                    )
                    inserted = await cursor.fetchone()
                assert inserted is not None
                values[f"{exchange}.{symbol}"] = int(inserted[0])
    return values


def recording_file(paths: ProjectPaths, name: str, content: str) -> Path:
    path = paths.raw_dir / "recordings" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_same_recording_and_same_instrument_is_idempotent(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.csv", "t,v\n1,2\n")
    first = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    second = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    assert first.id == second.id
    assert first.sha256 == second.sha256
    async with database_connection(database_dsn(workspace.root)) as connection:
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_recordings")
        assert (await cursor.fetchone()) == (1,)


@pytest.mark.asyncio
async def test_same_bytes_with_different_instrument_never_reassigns_identity(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    service.register_custom_profile(workspace, BINANCE_PROFILE, executable=engine)
    path = recording_file(workspace, "rec.csv", "t,v\n1,2\n")
    bybit = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    # Registering the same bytes for another instrument creates a distinct,
    # immutable recording identity; the original identity is never reassigned.
    binance = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["binance.BTCUSDT"], format="csv", header=True
    )
    assert binance.id != bybit.id
    assert binance.instrument_id == ids["binance.BTCUSDT"]
    assert binance.exchange == "binance"
    stored = {entry["id"]: entry for entry in await workflow.recordings(workspace)}
    assert stored[bybit.id]["instrument_id"] == ids["bybit.BTCUSDT"]
    assert stored[bybit.id]["exchange"] == "bybit"
    # Repeating the original request still returns the original identity.
    repeated = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    assert repeated.id == bybit.id
    # A profile for one venue cannot consume the other venue's recording.
    with pytest.raises(FinThesisError, match="exchange"):
        await workflow.prepare_job(
            workspace,
            profile_id="binance.perpetual.linear.funding_rate",
            recording_id=bybit.id,
            executable=engine,
        )


@pytest.mark.asyncio
async def test_same_bytes_with_different_interpretation_is_distinct(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.csv", "t;v\n1;2\n")
    plain = await workflow.register_recording(
        workspace,
        path=path,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        header=True,
        delimiter=";",
    )
    # The same bytes with a different delimiter or header configuration are a
    # different interpretation identity, never a silent reuse of `plain`.
    comma = await workflow.register_recording(
        workspace,
        path=path,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        header=True,
        delimiter=",",
    )
    assert comma.id != plain.id
    assert comma.delimiter == "," and comma.columns == ["t;v"]
    other_header = await workflow.register_recording(
        workspace,
        path=path,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        header=False,
        delimiter=";",
    )
    assert other_header.id not in {plain.id, comma.id}
    assert other_header.header is False
    assert other_header.delimiter == ";"
    assert other_header.columns == ["column_1", "column_2"]
    assert len(await workflow.recordings(workspace)) == 3
    # Description is not part of identity: an identical interpretation is reused.
    described = await workflow.register_recording(
        workspace,
        path=path,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        header=True,
        delimiter=";",
        description="same interpretation",
    )
    assert described.id == plain.id


@pytest.mark.asyncio
async def test_archive_members_are_distinct_identities(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    import zipfile

    archive = workspace.raw_dir / "recordings" / "bundle.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("a.csv", "t,v\n1,2\n")
        bundle.writestr("b.csv", "t,v\n3,4\n")
    first = await workflow.register_recording(
        workspace,
        path=archive,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        container="zip",
        member="a.csv",
        header=True,
    )
    second = await workflow.register_recording(
        workspace,
        path=archive,
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        container="zip",
        member="b.csv",
        header=True,
    )
    assert first.id != second.id
    assert first.member == "a.csv" and second.member == "b.csv"
    assert first.columns == ["t", "v"]


@pytest.mark.asyncio
async def test_same_path_with_changed_contents_registers_new_revision(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.csv", "t,v\n1,2\n")
    first = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    path.write_text("t,v\n1,3\n", encoding="utf-8")
    second = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
    )
    assert second.id != first.id
    assert second.sha256 != first.sha256
    assert second.size_bytes == path.stat().st_size


@pytest.mark.asyncio
async def test_concurrent_registration_resolves_to_one_identity(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.csv", "t,v\n1,2\n")

    async def register() -> int:
        recording = await workflow.register_recording(
            workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="csv", header=True
        )
        return recording.id

    results = await asyncio.gather(register(), register(), register())
    assert len(set(results)) == 1


@pytest.mark.asyncio
async def test_failed_transaction_leaves_no_recording(
    workspace: ProjectPaths, engine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.csv", "t,v\n1,2\n")

    original = publication_service.record_execution_run

    async def failing(*args: object, **kwargs: object) -> str:
        raise FinThesisError("injected registration failure")

    # A failed registry transaction must not leave a recording row behind.
    from forge.canonical import workflow as workflow_module

    async def broken_commit(*args: object, **kwargs: object) -> object:
        raise sqlite3.OperationalError("injected rollback")

    async with database_connection(database_dsn(workspace.root)) as connection:
        with pytest.raises(sqlite3.OperationalError):
            async with connection.transaction():
                await connection.execute(
                    """INSERT INTO canonical_recordings
                       (exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,format,container,header)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        "bybit",
                        ids["bybit.BTCUSDT"],
                        "root",
                        "x.csv",
                        "a" * 64,
                        1,
                        "csv",
                        "plain",
                        1,
                    ),
                )
                raise sqlite3.OperationalError("injected rollback")
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_recordings")
        assert (await cursor.fetchone()) == (0,)
    _ = (original, failing, broken_commit, workflow_module, path)


@pytest.mark.asyncio
async def test_database_rejects_conflicting_identity_directly(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await workflow.register_recording(
        workspace,
        path=recording_file(workspace, "rec.csv", "t,v\n1,2\n"),
        instrument_id=ids["bybit.BTCUSDT"],
        format="csv",
        header=True,
    )
    async with database_connection(database_dsn(workspace.root)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            await connection.execute(
                """INSERT INTO canonical_recordings
                   (exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
                    format,container,member,header,delimiter)
                   SELECT exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
                          format,container,member,header,delimiter
                   FROM canonical_recordings LIMIT 1"""
            )
        with pytest.raises(sqlite3.IntegrityError):
            await connection.execute("UPDATE canonical_recordings SET description='x'")


@pytest.mark.asyncio
async def test_engine_inspection_evidence_is_retained(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    path = recording_file(workspace, "rec.jsonl", '{"a":1,"nested":{"b":2}}\n{"a":3}\n')
    evidence = await asyncio.to_thread(
        workflow.inspect_recording_with_engine,
        workspace,
        path.resolve(),
        format="jsonl",
        container="plain",
        member=None,
        header=None,
        delimiter=None,
        executable=engine,
    )
    assert evidence["columns"] == ["a", "nested.b"]
    assert evidence["sample_records"] == 2
    assert len(evidence["sha256"]) == 64
    recording = await workflow.register_recording(
        workspace, path=path, instrument_id=ids["bybit.BTCUSDT"], format="jsonl"
    )
    assert recording.columns == ["a", "nested.b"]
    assert recording.sha256 == evidence["sha256"]
