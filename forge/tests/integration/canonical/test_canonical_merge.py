"""Homogeneous chronological merge of compatible custom canonical datasets."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from forge.canonical import merge as merge_service
from forge.canonical import publications as publication_service
from forge.canonical import service, workflow
from forge.historical.archives.storage.files import disk
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]

SCHEMA = """schema_version = 1

[schema]
id = "pulse_observation"
version = 1

[[fields]]
name = "strength"
type = "decimal"
precision = 38
scale = 12
nullable = false

[[fields]]
name = "wide"
type = "decimal"
precision = 60
scale = 20
nullable = true

[[fields]]
name = "label"
type = "string"
nullable = true
"""

PROFILE = """schema_version = 2
kind = "canonical_profile"
id = "bybit.perpetual.linear.pulse_observation"
format_code = "bybit-pulse-v1"
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"

[source]
container = "plain"
format = "csv"
header = true
ordering = "chronological"

[normalization]
target = "custom"
canonical_schema = "pulse_observation@1"
timestamp_encoding = "milliseconds"
null_values = [""]
trim = true

[normalization.mapping]
event_timestamp_ns = "t"
strength = "s"
wide = "w"
label = "l"
"""

INCOMPATIBLE_SCHEMA = SCHEMA.replace("pulse_observation", "pulse_observation_v2").replace(
    "version = 1", "version = 1"
)
INCOMPATIBLE_PROFILE = PROFILE.replace("pulse_observation", "pulse_observation_v2").replace(
    'id = "bybit.perpetual.linear.pulse_observation_v2"',
    'id = "bybit.perpetual.linear.pulse_observation_v2"',
)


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


async def instruments(paths: ProjectPaths) -> list[int]:
    values: list[int] = []
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            cursor = await connection.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'")
            row = await cursor.fetchone()
            assert row is not None
            for symbol in ("BTCUSDT", "ETHUSDT"):
                cursor = await connection.execute(
                    """INSERT INTO catalog_instruments
                       (exchange_id,symbol,instrument_type,market_category)
                       VALUES (?,?,?,?) ON CONFLICT DO NOTHING RETURNING id""",
                    (int(row[0]), symbol, "perpetual", "linear"),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    cursor = await connection.execute(
                        "SELECT id FROM catalog_instruments WHERE symbol=?", (symbol,)
                    )
                    inserted = await cursor.fetchone()
                assert inserted is not None
                values.append(int(inserted[0]))
    return values


def write(paths: ProjectPaths, name: str, content: str) -> Path:
    path = paths.raw_dir / "recordings" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


async def publish(
    paths: ProjectPaths,
    engine: Path,
    *,
    name: str,
    content: str,
    instrument_id: int,
    dataset_name: str,
) -> dict[str, Any]:
    recording = await workflow.register_recording(
        paths,
        path=write(paths, name, content),
        instrument_id=instrument_id,
        format="csv",
        header=True,
    )
    prepared = await workflow.prepare_job(
        paths,
        profile_id="bybit.perpetual.linear.pulse_observation",
        recording_id=recording.id,
        dataset_name=dataset_name,
        executable=engine,
    )
    return await workflow.execute_job(paths, prepared, executable=engine)


def merge_job(prepared: dict[str, Any], **changes: Any) -> dict[str, Any]:
    import hashlib
    import json

    document = json.loads(json.dumps(prepared["merge"]))
    for key, value in changes.items():
        document[key] = value
    updated = dict(prepared)
    updated["merge"] = document
    updated["merge_sha256"] = hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return updated


@pytest.mark.asyncio
async def test_merge_two_instruments_and_recordings_chronologically(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    service.register_custom_profile(workspace, PROFILE, executable=engine)

    # Overlapping timestamps, equal timestamps across inputs, nullable fields,
    # both Decimal128 and Decimal256 columns.
    first = await publish(
        workspace,
        engine,
        name="a.csv",
        content=(
            "t,s,w,l\n"
            "1000,0.000000000001,123456789012345678901234567890.12345678901234567890,A1\n"
            "3000,0.000000000003,,A3\n"
        ),
        instrument_id=ids[0],
        dataset_name="pulse-a",
    )
    second = await publish(
        workspace,
        engine,
        name="b.csv",
        content=(
            "t,s,w,l\n"
            "1000,0.000000000002,,B1\n"
            "2000,0.000000000003,1.5,B2\n"
            "3000,0.000000000004,2.5,\n"
        ),
        instrument_id=ids[1],
        dataset_name="pulse-b",
    )
    dataset_a = first["registration"]["dataset_id"]
    dataset_b = second["registration"]["dataset_id"]

    prepared = await merge_service.prepare_merge_job(
        workspace,
        dataset_ids=[dataset_a, dataset_b],
        dataset_name="pulse-merged",
        executable=engine,
    )
    receipt = await merge_service.execute_merge(workspace, prepared, executable=engine)
    assert receipt["operation"] == "merge_custom"
    assert receipt["events_written"] == 5
    assert receipt["integrity_status"] == "ok"
    assert receipt["schema"]["fingerprint"] == first["schema"]["fingerprint"]

    publications = await publication_service.find_publications(workspace, operation="merge")
    assert len(publications) == 1
    merged = publications[0]
    assert merged["rows"] == 5
    assert merged["canonical_schema"]["fingerprint"] == first["schema"]["fingerprint"]
    assert merged["instrument_id"] is None  # multi-instrument output
    assert merged["profile"] == {
        "id": "homogeneous-merge",
        "fingerprint": first["schema"]["fingerprint"],
    }
    lineage = await publication_service.merge_lineage(workspace, merged["dataset_id"])
    assert [entry["input_dataset_id"] for entry in lineage] == [dataset_a, dataset_b]
    assert [entry["input_rows"] for entry in lineage] == [2, 3]

    # Deterministic ordering: timestamp, then input ordinal, then file/row order.
    from forge.datasets import MarketData

    market = MarketData(root=workspace.root, data_root=workspace.data_root)
    found = market.discover(scope="all").find(operation="merge")
    assert len(found) == 1
    dataset = found.one()
    batch = next(
        dataset.batches(
            columns=[
                "event_timestamp_ns",
                "instrument_id",
                "strength",
                "wide",
                "label",
            ],
            batch_size=16,
        )
    )
    rows = batch.to_pydict()
    # Milliseconds in the source become nanoseconds in the canonical envelope.
    assert rows["event_timestamp_ns"] == [
        1_000_000_000,
        1_000_000_000,
        2_000_000_000,
        3_000_000_000,
        3_000_000_000,
    ]
    assert rows["label"] == ["A1", "B1", "B2", "A3", None]
    assert rows["instrument_id"] == [ids[0], ids[1], ids[1], ids[0], ids[1]]
    # Exact decimals preserved, both Decimal128 and Decimal256.
    assert format(rows["strength"][0], "f") == "0.000000000001"
    assert format(rows["wide"][0], "f") == "123456789012345678901234567890.12345678901234567890"
    assert rows["wide"][1] is None
    frame = dataset.scan(columns=["instrument_id", "strength"]).collect()
    assert frame.height == 5


@pytest.mark.asyncio
async def test_merge_rejects_incompatible_schema_fingerprints(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    await service.register_schema(workspace, INCOMPATIBLE_SCHEMA, executable=engine)
    service.register_custom_profile(workspace, PROFILE, executable=engine)
    service.register_custom_profile(workspace, INCOMPATIBLE_PROFILE, executable=engine)
    first = await publish(
        workspace,
        engine,
        name="a.csv",
        content="t,s,w,l\n1000,0.000000000001,,A\n",
        instrument_id=ids[0],
        dataset_name="pulse-a",
    )
    recording = await workflow.register_recording(
        workspace,
        path=write(workspace, "b.csv", "t,s,w,l\n2000,0.000000000002,,B\n"),
        instrument_id=ids[0],
        format="csv",
        header=True,
    )
    other = await workflow.prepare_job(
        workspace,
        profile_id="bybit.perpetual.linear.pulse_observation_v2",
        recording_id=recording.id,
        dataset_name="pulse-v2",
        executable=engine,
    )
    second = await workflow.execute_job(workspace, other, executable=engine)
    with pytest.raises(FinThesisError, match="all merge inputs must share"):
        await merge_service.prepare_merge_job(
            workspace,
            dataset_ids=[first["registration"]["dataset_id"], second["registration"]["dataset_id"]],
            executable=engine,
        )


@pytest.mark.asyncio
async def test_merge_rejects_corrupted_input_and_stale_manifest_pin(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    service.register_custom_profile(workspace, PROFILE, executable=engine)
    first = await publish(
        workspace,
        engine,
        name="a.csv",
        content="t,s,w,l\n1000,0.000000000001,,A\n",
        instrument_id=ids[0],
        dataset_name="pulse-a",
    )
    second = await publish(
        workspace,
        engine,
        name="b.csv",
        content="t,s,w,l\n2000,0.000000000002,,B\n",
        instrument_id=ids[0],
        dataset_name="pulse-b",
    )
    prepared = await merge_service.prepare_merge_job(
        workspace,
        dataset_ids=[first["registration"]["dataset_id"], second["registration"]["dataset_id"]],
        dataset_name="pulse-merged",
        executable=engine,
    )
    # Tampered input file fails Engine verification before merging.
    publication = await publication_service.find_publications(workspace)
    file_path = next(
        Path(item["storage_root"])
        for item in publication
        if item["dataset_id"] == second["registration"]["dataset_id"]
    )
    physical = next(file_path.glob("data/*.parquet"))
    original = physical.read_bytes()
    physical.write_bytes(original + b"\x00")
    with pytest.raises(FinThesisError, match="merge"):
        await merge_service.execute_merge(workspace, prepared, executable=engine)
    assert not await disk(Path(prepared["output"]["staging_path"]).exists)
    assert not await disk(Path(prepared["output"]["dataset_path"]).exists)
    physical.write_bytes(original)
    # A stale manifest pin is rejected explicitly.
    stale = merge_job(
        prepared,
        inputs=[
            {**prepared["merge"]["inputs"][0], "manifest_sha256": "0" * 64},
            prepared["merge"]["inputs"][1],
        ],
    )
    with pytest.raises(FinThesisError, match="changed since preparation"):
        await merge_service.execute_merge(workspace, stale, executable=engine)


@pytest.mark.asyncio
async def test_merge_recovery_is_idempotent_and_requires_registered_inputs(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    service.register_custom_profile(workspace, PROFILE, executable=engine)
    first = await publish(
        workspace,
        engine,
        name="a.csv",
        content="t,s,w,l\n1000,0.000000000001,,A\n",
        instrument_id=ids[0],
        dataset_name="pulse-a",
    )
    second = await publish(
        workspace,
        engine,
        name="b.csv",
        content="t,s,w,l\n2000,0.000000000002,,B\n",
        instrument_id=ids[0],
        dataset_name="pulse-b",
    )
    prepared = await merge_service.prepare_merge_job(
        workspace,
        dataset_ids=[first["registration"]["dataset_id"], second["registration"]["dataset_id"]],
        dataset_name="pulse-merged",
        executable=engine,
    )
    # Simulate an interrupted registration: the Engine published, SQLite did not record.
    import json

    from forge.historical.engine.managed import supervised

    document_path = workspace.runs_dir / "merge-interrupted.json"
    document_path.parent.mkdir(parents=True, exist_ok=True)
    document_path.write_text(json.dumps(prepared["merge"]), encoding="utf-8")
    response = supervised(
        [str(engine), "--canonical-merge", str(document_path)], cwd=workspace.root, timeout=600
    )
    payload = json.loads(response.stdout)
    assert payload["status"] == "complete", payload
    assert await publication_service.find_publications(workspace, operation="merge") == []
    recovered = await merge_service.recover_merge(workspace, prepared, executable=engine)
    assert recovered["registration"]["publication"] == "registered"
    again = await merge_service.recover_merge(workspace, prepared, executable=engine)
    assert again["registration"]["publication"] == "reused"
    assert again["registration"]["dataset_id"] == recovered["registration"]["dataset_id"]
    # Merge requires at least two registered inputs.
    with pytest.raises(FinThesisError, match="at least two"):
        await merge_service.prepare_merge_job(
            workspace, dataset_ids=[first["registration"]["dataset_id"]], executable=engine
        )


@pytest.mark.asyncio
async def test_nested_merge_preserves_complete_lineage(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, SCHEMA, executable=engine)
    service.register_custom_profile(workspace, PROFILE, executable=engine)
    first = await publish(
        workspace,
        engine,
        name="a.csv",
        content="t,s,w,l\n1000,0.000000000001,,A1\n2000,0.000000000002,,A2\n",
        instrument_id=ids[0],
        dataset_name="lineage-a",
    )
    second = await publish(
        workspace,
        engine,
        name="b.csv",
        content="t,s,w,l\n1500,0.000000000003,,B1\n",
        instrument_id=ids[1],
        dataset_name="lineage-b",
    )
    third = await publish(
        workspace,
        engine,
        name="c.csv",
        content="t,s,w,l\n2500,0.000000000004,,C1\n",
        instrument_id=ids[0],
        dataset_name="lineage-c",
    )
    first_id = first["registration"]["dataset_id"]
    second_id = second["registration"]["dataset_id"]
    third_id = third["registration"]["dataset_id"]
    prepared = await merge_service.prepare_merge_job(
        workspace,
        dataset_ids=[first_id, second_id],
        dataset_name="lineage-ab",
        executable=engine,
    )
    merged = await merge_service.execute_merge(workspace, prepared, executable=engine)
    merged_id = merged["registration"]["dataset_id"]
    nested = await merge_service.prepare_merge_job(
        workspace,
        dataset_ids=[merged_id, third_id],
        dataset_name="lineage-abc",
        executable=engine,
    )
    final = await merge_service.execute_merge(workspace, nested, executable=engine)
    assert final["events_written"] == 4
    final_id = final["registration"]["dataset_id"]
    lineage = await publication_service.publication_lineage(workspace, final_id)
    assert sorted(item["input_dataset_id"] for item in lineage["merge_lineage"]) == sorted(
        [merged_id, third_id]
    )
    merge_inputs = lineage["merge_inputs"]
    assert [entry["dataset_id"] for entry in merge_inputs] == [merged_id, third_id]
    nested_entry, leaf_entry = merge_inputs
    assert len(nested_entry["streams"]) == 2
    assert sorted(stream["stream_id"] for stream in nested_entry["streams"]) == [
        "bybit.perpetual.linear.BTCUSDT.pulse_observation",
        "bybit.perpetual.linear.ETHUSDT.pulse_observation",
    ]
    assert len(nested_entry["recordings"]) == 2
    assert {entry["manifest_sha256"] for entry in nested_entry["source_publications"]} == {
        first["manifest_sha256"],
        second["manifest_sha256"],
    }
    ancestor_paths = {entry["path"] for entry in nested_entry["source_publications"]}
    assert len(ancestor_paths) == 2
    assert len(leaf_entry["recordings"]) == 1
    assert leaf_entry["source_publications"] == []
    assert len(lineage["source_recordings"]) == 3
    assert len(lineage["source_publications"]) == 2
