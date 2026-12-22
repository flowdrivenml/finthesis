"""Programmatic canonical schema, normalization and merge research workflow."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from forge.datasets import MarketData
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.errors import FinThesisError
from forge.workflows import Workflows

ROOT = Path(__file__).resolve().parents[4]

SCHEMA = """schema_version = 1

[schema]
id = "flux_reading"
version = 1
description = "Programmatic canonical observation"

[[fields]]
name = "magnitude"
type = "decimal"
precision = 38
scale = 12
nullable = false

[[fields]]
name = "note"
type = "string"
nullable = true
"""

PROFILE = """schema_version = 2
kind = "canonical_profile"
id = "bybit.perpetual.linear.flux_reading"
format_code = "bybit-flux-v1"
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
canonical_schema = "flux_reading@1"
timestamp_encoding = "milliseconds"
null_values = [""]
trim = true

[normalization.mapping]
event_timestamp_ns = "t"
magnitude = "m"
note = "n"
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


@pytest.mark.asyncio
async def test_researcher_workflow_through_public_python_api(tmp_path: Path, engine: Path) -> None:
    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").write_text('[project]\nname = "finthesis"\n', encoding="utf-8")
    async with database_connection(database_dsn(root)) as connection:
        async with connection.transaction():
            cursor = await connection.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'")
            exchange = await cursor.fetchone()
            assert exchange is not None
            cursor = await connection.execute(
                """INSERT INTO catalog_instruments
                   (exchange_id,symbol,instrument_type,market_category)
                   VALUES (?,?,?,?) RETURNING id""",
                (int(exchange[0]), "BTCUSDT", "perpetual", "linear"),
            )
            inserted = await cursor.fetchone()
            assert inserted is not None
            instrument_id = int(inserted[0])

    workflows = Workflows.open(project_root=root, testing=True)
    schemas = workflows.schemas

    # Define, validate and register a schema.
    validation = schemas.validate(SCHEMA)
    assert validation["valid"] is True
    registered = await schemas.register(SCHEMA)
    assert registered["reference"] == "flux_reading@1"
    assert any(item["reference"] == "flux_reading@1" for item in schemas.available())
    exported = schemas.export("flux_reading@1")
    assert 'id = "flux_reading"' in exported and "version = 1" in exported

    # Define and register a profile targeting the schema.
    profile = schemas.register_profile(PROFILE)
    assert profile["id"] == "bybit.perpetual.linear.flux_reading"
    assert [item["id"] for item in schemas.profiles()] == [profile["id"]]

    # Register a recording through the Engine inspection path.
    raw = root / "data/raw/recordings"
    raw.mkdir(parents=True)
    first = raw / "flux-a.csv"
    second = raw / "flux-b.csv"
    first.write_text("t,m,n\n1000,0.000000000001,A\n2000,0.000000000002,B\n", encoding="utf-8")
    second.write_text("t,m,n\n1500,0.000000000003,\n", encoding="utf-8")
    evidence = await schemas.inspect_recording(path=first, format="csv", header=True)
    assert evidence["columns"] == ["t", "m", "n"]
    recording_a = await schemas.register_recording(
        path=first, instrument_id=instrument_id, format="csv", header=True
    )
    recording_b = await schemas.register_recording(
        path=second, instrument_id=instrument_id, format="csv", header=True
    )
    assert recording_a["sha256"] == evidence["sha256"]
    assert len(await schemas.recordings()) == 2

    # Prepare, inspect, then execute normalization with automatic identities.
    prepared = await schemas.prepare(profile_id=profile["id"], recording_id=recording_a["id"])
    assert prepared["identities_allocated"] is True
    receipt_a = await schemas.execute(prepared)
    assert receipt_a["events_written"] == 2
    assert receipt_a["integrity_status"] == "ok"
    receipt_b = await schemas.normalize(profile_id=profile["id"], recording_id=recording_b["id"])
    assert receipt_b["events_written"] == 1

    # Homogeneous merge with automatic identities.
    merged = await schemas.merge(
        dataset_ids=[
            receipt_a["registration"]["dataset_id"],
            receipt_b["registration"]["dataset_id"],
        ]
    )
    assert merged["events_written"] == 3
    assert merged["operation"] == "merge_custom"
    lineage = await schemas.lineage(merged["registration"]["dataset_id"])
    assert [item["input_dataset_id"] for item in lineage["merge_lineage"]] == [
        receipt_a["registration"]["dataset_id"],
        receipt_b["registration"]["dataset_id"],
    ]

    # Discovery by schema identity, fingerprint, instrument and interval.
    fingerprint = registered["fingerprint"]
    by_schema = await schemas.publications(schema_id="flux_reading")
    assert len(by_schema) == 3
    by_fingerprint = await schemas.publications(schema_fingerprint=fingerprint)
    assert len(by_fingerprint) == 3
    # A homogeneous merge spans instruments and has no single instrument id.
    by_instrument = await schemas.publications(instrument_id=instrument_id)
    assert len(by_instrument) == 2
    assert {item["operation"] for item in by_instrument} == {"normalize"}
    normalized_only = await schemas.publications(operation="normalize")
    assert len(normalized_only) == 2
    by_interval = await schemas.publications(
        schema_id="flux_reading", start=1_000_000_000, end=2_000_000_000
    )
    assert {item["operation"] for item in by_interval} == {"normalize", "merge"}
    integrity = await schemas.integrity(receipt_a["registration"]["dataset_id"])
    assert integrity["integrity_status"] == "ok"
    assert integrity["rows"] == 2

    # Research access: Arrow batches and lazy Polars queries.
    market = MarketData(root=root)
    catalog = market.discover(scope="all")
    assert catalog.diagnostics == ()
    merged_dataset = catalog.find(operation="merge").one()
    batch = next(merged_dataset.batches(columns=["instrument_id", "magnitude"]))
    rows = batch.to_pydict()
    assert rows["instrument_id"] == [instrument_id] * 3
    assert [format(value, "f") for value in rows["magnitude"]] == [
        "0.000000000001",
        "0.000000000003",
        "0.000000000002",
    ]
    frame = merged_dataset.scan(columns=["magnitude"]).collect()
    assert frame.height == 3
    registered_publications = await market.canonical_datasets(
        schema_id="flux_reading", testing=True
    )
    assert len(registered_publications) == 3

    # Recovery is idempotent through the Python API.
    recovered = await schemas.recover(prepared)
    assert recovered["registration"]["publication"] == "reused"

    # Incompatible merge is rejected explicitly.
    with pytest.raises(FinThesisError):
        await schemas.merge(dataset_ids=[receipt_a["registration"]["dataset_id"]])
