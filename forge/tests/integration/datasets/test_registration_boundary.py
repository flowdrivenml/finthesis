"""Fault injection at the Engine evidence / SQLite boundary with disposable registries."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from forge.historical.normalization import datasets
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.sqlite import AsyncCursor, TupleRow
from forge.shared.paths import ProjectPaths
from forge.tests.registration_oracle import registration_fixture

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


def publication(root: Path, identifier: int, count: int) -> dict[str, Any]:
    files = [
        {
            "path": f"part-{index}.parquet",
            "rows": 1,
            "size_bytes": 1,
            "start_timestamp_ns": 1727683200000000001 + index,
            "end_timestamp_ns": 1727683200000000002 + index,
        }
        for index in range(count)
    ]
    location = root / str(identifier)
    return registration_fixture(
        {
            "operation": "merge",
            "content_type": "trades",
            "path": str(location),
            "manifest_path": str(location / "manifest.json"),
            "manifest_sha256": "a" * 64,
            "processing_job_sha256": "b" * 64,
            "engine_dataset_id": str(identifier),
            "instrument_namespace": "isolated",
            "manifest": {"files": files},
            "resolved_job": {"job_id": identifier},
            "inventory_sha256": {item["path"]: "d" * 64 for item in files},
            "merge_inputs": [],
        }
    )


async def sizes(root: Path) -> tuple[int, int]:
    async with database_connection(database_dsn(root)) as c:
        row = await (
            await c.execute("""SELECT (SELECT count(*) FROM historical_dataset_publications),
            (SELECT count(*) FROM historical_datasets)""")
        ).fetchone()
        assert row
        return row[0], row[1]


@pytest.mark.parametrize("count", [75, 512])
async def test_metadata_only_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    records = [publication(tmp_path, 1, count), publication(tmp_path, 2, 1)]
    insert_calls = 0
    original = AsyncCursor[TupleRow].execute
    active = False

    async def execute(
        cursor: AsyncCursor[TupleRow], query: str, *args: Any, **kwargs: Any
    ) -> AsyncCursor[TupleRow]:
        nonlocal insert_calls, active
        if query.startswith("INSERT INTO historical_datasets("):
            insert_calls += 1
        result = await original(cursor, query, *args, **kwargs)
        active = cursor.connection.in_transaction
        return result

    def guard(name: str) -> None:
        method = getattr(Path, name)

        def checked(self: Path, *args: Any, **kwargs: Any) -> Any:
            assert not active, f"filesystem operation in writer: {name}({self})"
            assert self.suffix not in {".parquet", ".gz", ".zip"}
            return method(self, *args, **kwargs)

        monkeypatch.setattr(Path, name, checked)

    monkeypatch.setattr(AsyncCursor, "execute", execute)
    for name in ("open", "resolve", "stat", "read_bytes", "read_text"):
        guard(name)
    events: list[str] = []

    def observe(phase: str) -> None:
        assert not active
        events.append(phase)

    result = await datasets.register_verified(
        paths, records, receipt_directory=tmp_path / "fresh", progress=observe
    )
    assert result["registration"] == "registered", result.get("error")
    assert result["transaction"] == "committed" and result["receipt_persisted"]
    assert insert_calls == (count + 63) // 64 + 1
    assert len(set(result["catalogue_dataset_ids"].values())) == count + 1
    assert events == [
        "registry_identity",
        "metadata_preparation",
        "sqlite_writer_wait",
        "receipt_persistence",
        "complete",
    ]
    durations = result["registration_timings_ms"]
    assert set(durations) >= {
        "metadata_preparation",
        "registry_identity",
        "sqlite_writer_wait",
        "publication_persistence",
        "file_metadata_persistence",
        "relationship_persistence",
        "transaction_commit",
        "receipt_persistence",
    }
    assert all(value >= 0 for value in durations.values())
    assert durations["total"] >= sum(value for key, value in durations.items() if key != "total")
    repeated = await datasets.register_verified(
        paths, records, receipt_directory=tmp_path / "repeat"
    )
    assert repeated["catalogue_dataset_ids"] == result["catalogue_dataset_ids"]
    assert repeated["counts"]["reused"] == count + 1


@pytest.mark.parametrize("where", ["files", "commit", "receipt"])
async def test_interruption_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    records = [publication(tmp_path, 1, 75), publication(tmp_path, 2, 1)]
    original = AsyncCursor[TupleRow].execute
    write = datasets.write_job
    reached = False

    async def execute(
        cursor: AsyncCursor[TupleRow], query: str, *args: Any, **kwargs: Any
    ) -> AsyncCursor[TupleRow]:
        nonlocal reached
        result = await original(cursor, query, *args, **kwargs)
        if (where == "files" and query.startswith("INSERT INTO historical_datasets(")) or (
            where == "commit" and query == "COMMIT"
        ):
            reached = True
            raise asyncio.CancelledError
        return result

    def save(path: Path, document: dict[str, object]) -> None:
        nonlocal reached
        if where == "receipt" and path.name == "registration-result.json":
            reached = True
            raise OSError("fixture: volume full after COMMIT")
        write(path, document)

    async def run() -> dict[str, Any]:
        return await datasets.register_verified(
            paths, records, receipt_directory=tmp_path / "initial"
        )

    with monkeypatch.context() as patch:
        patch.setattr(AsyncCursor, "execute", execute)
        patch.setattr(datasets, "write_job", save)
        if where == "receipt":
            result = await run()
            assert result["transaction"] == "committed" and not result["receipt_persisted"]
            assert result["registration"] == "pending"
        else:
            with pytest.raises(asyncio.CancelledError):
                await run()
            result = json.loads((tmp_path / "initial/registration-result.json").read_text())
            assert result["registration"] == "interrupted"
            assert result["transaction"] == ("rolled_back" if where == "files" else "uncertain")
    assert reached and (tmp_path / "initial/registration-intent.json").exists()
    assert await sizes(tmp_path) == ((0, 0) if where == "files" else (2, 76))
    recovered = await datasets.register_verified(
        paths, records, receipt_directory=tmp_path / "recovered"
    )
    assert recovered["registration"] == "registered"
    assert recovered["counts"]["new"] == (76 if where == "files" else 0)
    assert await sizes(tmp_path) == (2, 76)


@pytest.mark.parametrize("invalid", ["registry", "version", "missing", "parent", "path"])
async def test_invalid_associations(tmp_path: Path, invalid: str) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    record = publication(tmp_path, 1, 1)
    execution = None
    match invalid:
        case "registry":
            execution = {"registry_id": "wrong"}
        case "version":
            record["registration_version"] = 2
        case "missing":
            del record["file_summaries"]
        case "parent":
            record["file_summaries"][0]["contributing_dataset_ids"] = [12]
        case "path":
            record["file_summaries"][0]["path"] = "../outside.parquet"
        case _:
            raise AssertionError(invalid)
    result = await datasets.register_verified(
        paths, [record], receipt_directory=tmp_path / "invalid", execution=execution
    )
    assert result["registration"] in {"pending", "failed"}
    assert result["transaction"] == "not_started"
    assert await sizes(tmp_path) == (0, 0)


async def test_writer_wait_observable(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    waiting = asyncio.Event()

    def observer(phase: str) -> None:
        if phase == "sqlite_writer_wait":
            waiting.set()

    async with asyncio.timeout(5):
        async with database_connection(database_dsn(tmp_path)) as writer, writer.transaction():
            task = asyncio.create_task(
                datasets.register_verified(
                    paths,
                    [publication(tmp_path, 1, 1)],
                    receipt_directory=tmp_path / "wait",
                    progress=observer,
                )
            )
            await waiting.wait()
            assert not task.done()
        result = await task
        assert result["registration"] == "registered"
        assert result["registration_timings_ms"]["sqlite_writer_wait"] > 0


async def test_second_publication_conflict_rolls_back_first(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    existing = publication(tmp_path, 2, 1)
    first = await datasets.register_verified(
        paths, [existing], receipt_directory=tmp_path / "first"
    )
    assert first["registration"] == "registered"
    failed = await datasets.register_verified(
        paths,
        [publication(tmp_path, 1, 75), {**existing, "manifest_sha256": "b" * 64}],
        receipt_directory=tmp_path / "conflict",
    )
    assert failed["transaction"] == "rolled_back"
    assert failed["registration_phase"] == "publication_persistence"
    assert await sizes(tmp_path) == (1, 1)
