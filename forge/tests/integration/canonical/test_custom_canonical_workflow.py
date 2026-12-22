"""End-to-end custom canonical schema tests against the compiled Rust Engine."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, cast

import pytest

from forge.canonical import publications as publication_service
from forge.canonical import service, workflow
from forge.datasets import MarketData
from forge.historical.archives.storage.files import disk
from forge.historical.engine.managed import supervised
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs/content/examples/canonical-schemas"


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


def example(name: str) -> str:
    """Read one tracked documentation example (schemas and profiles only)."""
    return (EXAMPLES / name).read_text(encoding="utf-8")


# Deterministic inline recordings: ignored external datasets are never required
# for a clean checkout to run the suite.
FUNDING_BYBIT_CSV = (
    "fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime\n"
    "1700000000000,0.000100000000000000,65000.50,64990.25,1700028800000\n"
    "1700003600000,-0.000237500000000000,,64981.75,1700032400000\n"
    "1700007200000,0.000125000000000000,65012.25,65005.00,1700036000000\n"
)
FUNDING_BINANCE_JSONL = (
    '{"eventTime":1700000000000,"fundingRate":"0.000100000000000000","markPrice":"65000.5",'
    '"indexPrice":"64990.25","nextFundingTime":"2023-11-15T06:13:20.000000000Z"}\n'
    '{"eventTime":1700003600000,"fundingRate":"-0.000237500000000000","markPrice":null,'
    '"indexPrice":"64981.75","nextFundingTime":"2023-11-15T07:13:20.000000000Z"}\n'
    '{"eventTime":1700007200000,"fundingRate":"0.000125000000000000","markPrice":"65012.25",'
    '"indexPrice":"65005.0","nextFundingTime":"2023-11-15T08:13:20.000000000Z"}\n'
)
OPEN_INTEREST_BYBIT_CSV = (
    "1700000000000,123456.789000000000000000,8029310200.500000000000000000\n"
    "1700000600000,123500.000000000000000000,8032000500.250000000000000000\n"
)
LIQUIDATION_BYBIT_JSONL = (
    '{"ts":1700000000000,"side":"Buy","price":"65000.12345678","qty_contracts":"250","id":"L-1001"}\n'
    '{"ts":1700000001000,"side":"Sell","price":"64999.5","qty_contracts":"1000","id":null}\n'
)


async def instruments(paths: ProjectPaths) -> dict[str, int]:
    values: dict[str, int] = {}
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            for exchange, symbol in (
                ("bybit", "BTCUSDT"),
                ("binance", "BTCUSDT"),
                ("bybit", "ETHUSDT"),
            ):
                cursor = await connection.execute(
                    "SELECT id FROM catalog_exchanges WHERE code=?", (exchange,)
                )
                row = await cursor.fetchone()
                assert row is not None
                exchange_id = int(row[0])
                cursor = await connection.execute(
                    """INSERT INTO catalog_instruments
                       (exchange_id,symbol,instrument_type,market_category)
                       VALUES (?,?,?,?) ON CONFLICT DO NOTHING RETURNING id""",
                    (exchange_id, symbol, "perpetual", "linear"),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    cursor = await connection.execute(
                        "SELECT id FROM catalog_instruments WHERE exchange_id=? AND symbol=?",
                        (exchange_id, symbol),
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


def override_job(prepared: dict[str, Any], **changes: Any) -> dict[str, Any]:
    job = json.loads(json.dumps(prepared["job"]))
    for key, value in changes.items():
        job[key] = value
    updated = dict(prepared)
    updated["job"] = job
    updated["job_sha256"] = hashlib.sha256(
        json.dumps(job, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return updated


# -----------------------------------------------------------------------------
# Schema validation and registration
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "code", "field"),
    [
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "float64"\n'
            '[[fields]]\nname = "value"\ntype = "float64"\n',
            "duplicate_field",
            "value",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "event_timestamp_ns"\ntype = "int64"\n',
            "reserved_field",
            "event_timestamp_ns",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "uuid"\n',
            "unsupported_type",
            "value",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "decimal"\nprecision = 18\nscale = 19\n',
            "invalid_decimal_scale",
            "value",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "decimal"\nprecision = 99\nscale = 2\n',
            "invalid_decimal_precision",
            "value",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "side"\ntype = "enum"\n',
            "invalid_enum",
            "side",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "decimal"\nprecision = 18\nscale = 4\n'
            'minimum = "10"\nmaximum = "1"\n',
            "invalid_constraint",
            "value",
        ),
        (
            'schema_version = 1\n[schema]\nid = "broken"\nversion = 1\n'
            '[[fields]]\nname = "value"\ntype = "uint64"\ndefault = "-1"\n',
            "invalid_default",
            "value",
        ),
    ],
)
@pytest.mark.asyncio
async def test_invalid_schemas_report_field_and_code_before_processing(
    workspace: ProjectPaths, engine: Path, text: str, code: str, field: str
) -> None:
    validation = service.validate_schema_text(workspace, text, executable=engine)
    assert validation.valid is False
    assert any(issue.code == code and issue.field == field for issue in validation.issues)
    with pytest.raises(FinThesisError, match=code):
        await service.register_schema(workspace, text, executable=engine)
    assert not service.catalogue(workspace).exists() or not list(
        service.catalogue(workspace).rglob("*.toml")
    )


@pytest.mark.asyncio
async def test_schema_registration_is_versioned_and_conflict_safe(
    workspace: ProjectPaths, engine: Path
) -> None:
    text = example("funding_rate.toml")
    first = await service.register_schema(workspace, text, executable=engine)
    assert first["reference"] == "funding_rate@1"
    assert first["publication"] == "installed"
    assert len(first["fingerprint"]) == 64

    repeated = await service.register_schema(workspace, text, executable=engine)
    assert repeated["publication"] == "reused"
    assert repeated["fingerprint"] == first["fingerprint"]

    incompatible = text.replace("scale = 18", "scale = 6", 1)
    with pytest.raises(FinThesisError, match="a new version"):
        await service.register_schema(workspace, incompatible, executable=engine)

    upgraded = text.replace("\nversion = 1\n", "\nversion = 2\n", 1)
    second = await service.register_schema(workspace, upgraded, executable=engine)
    assert second["reference"] == "funding_rate@2"
    assert second["fingerprint"] != first["fingerprint"]

    installed = service.installed_schemas(workspace, executable=engine)
    assert [(item.id, item.version) for item in installed] == [
        ("funding_rate", 1),
        ("funding_rate", 2),
    ]
    assert service.export_schema(workspace, "funding_rate@1") == text
    assert service.find_installed(workspace, "funding_rate").version == 2

    async with database_connection(database_dsn(workspace.root)) as connection:
        cursor = await connection.execute(
            "SELECT id,version,fingerprint FROM canonical_schemas ORDER BY version"
        )
        assert [tuple(row) for row in await cursor.fetchall()] == [
            ("funding_rate", 1, first["fingerprint"]),
            ("funding_rate", 2, second["fingerprint"]),
        ]
        with pytest.raises(sqlite3.IntegrityError):
            await connection.execute("UPDATE canonical_schemas SET description='x'")
    with pytest.raises(FinThesisError, match="reserved"):
        await service.register_schema(
            workspace,
            example("funding_rate.toml")
            .replace('id = "funding_rate"', 'id = "trade"')
            .replace('canonical_schema = "funding_rate@1"', 'canonical_schema = "trade@1"'),
            executable=engine,
        )


# -----------------------------------------------------------------------------
# Normalization with multiple providers
# -----------------------------------------------------------------------------


async def prepare_example_dataset(
    paths: ProjectPaths,
    engine: Path,
    *,
    profile: str,
    recording_name: str,
    content: str,
    instrument_id: int,
    job_id: int,
    dataset_id: int,
    format: str,
    header: bool | None,
) -> dict[str, Any]:
    path = recording_file(paths, recording_name, content)
    recording = await workflow.register_recording(
        paths, path=path, instrument_id=instrument_id, format=format, header=header
    )
    return await workflow.prepare_job(
        paths,
        profile_id=profile,
        recording_id=recording.id,
        job_id=job_id,
        dataset_id=dataset_id,
        executable=engine,
    )


@pytest.mark.asyncio
async def test_two_provider_profiles_publish_equivalent_canonical_payloads(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, example("funding_rate.toml"), executable=engine)
    for profile in (
        "bybit.perpetual.linear.funding_rate.toml",
        "binance.perpetual.linear.funding_rate.toml",
    ):
        service.register_custom_profile(workspace, example(profile), executable=engine)

    bybit = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.funding_rate",
        recording_name="funding_bybit.csv",
        content=FUNDING_BYBIT_CSV,
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=11,
        dataset_id=111,
        format="csv",
        header=True,
    )
    binance = await prepare_example_dataset(
        workspace,
        engine,
        profile="binance.perpetual.linear.funding_rate",
        recording_name="funding_binance.jsonl",
        content=FUNDING_BINANCE_JSONL,
        instrument_id=ids["binance.BTCUSDT"],
        job_id=12,
        dataset_id=112,
        format="jsonl",
        header=None,
    )
    assert bybit["profile"]["id"] != binance["profile"]["id"]
    assert bybit["profile"]["fingerprint"] != binance["profile"]["fingerprint"]
    assert bybit["schema"]["fingerprint"] == binance["schema"]["fingerprint"]

    receipt_bybit = await workflow.execute_job(workspace, bybit, executable=engine)
    receipt_binance = await workflow.execute_job(workspace, binance, executable=engine)
    assert receipt_bybit["integrity_status"] == "ok"
    assert receipt_binance["integrity_status"] == "ok"
    assert receipt_bybit["events_written"] == receipt_binance["events_written"] == 3

    # The same canonical payload results from different source layouts.
    market = MarketData(root=workspace.root, data_root=workspace.data_root)
    catalog = market.discover(scope="all")
    assert catalog.diagnostics == ()
    assert len(catalog) == 2
    assert all(item.data_type == "custom" for item in catalog)
    payloads: list[list[tuple[str, str | None, str, object]]] = []
    for item in catalog:
        schema = item.schema()
        assert str(schema.field("funding_rate").type) == "decimal128(38, 18)"
        assert str(schema.field("mark_price").type) == "decimal128(38, 18)"
        assert str(schema.field("next_funding_timestamp_ns").type) == "int64"
        batch = next(
            item.batches(
                columns=[
                    "funding_rate",
                    "mark_price",
                    "index_price",
                    "next_funding_timestamp_ns",
                ],
                batch_size=16,
            )
        )
        rows = cast(dict[str, list[object]], batch.to_pydict())
        payloads.append(
            [
                (
                    str(rows["funding_rate"][index]),
                    None if rows["mark_price"][index] is None else str(rows["mark_price"][index]),
                    str(rows["index_price"][index]),
                    rows["next_funding_timestamp_ns"][index],
                )
                for index in range(batch.num_rows)
            ]
        )
        frame = item.scan(columns=["symbol", "funding_rate"]).collect()
        assert frame.height == 3
        assert frame.schema["funding_rate"] == __import__("polars").Decimal(38, 18)
    assert sorted(payloads[0]) == sorted(payloads[1])
    assert payloads[0][0] == (
        "0.000100000000000000",
        "65000.500000000000000000",
        "64990.250000000000000000",
        1_700_028_800_000_000_000,
    )
    assert payloads[0][1][1] is None
    assert payloads[0][2][3] == 1_700_036_000_000_000_000

    publications = await publication_service.find_publications(workspace, schema_id="funding_rate")
    assert len(publications) == 2
    assert {item["profile"]["id"] for item in publications} == {
        "bybit.perpetual.linear.funding_rate",
        "binance.perpetual.linear.funding_rate",
    }
    assert {item["integrity_status"] for item in publications} == {"ok"}
    bybit_registered = next(
        item
        for item in publications
        if item["profile"]["id"] == "bybit.perpetual.linear.funding_rate"
    )
    assert bybit_registered["canonical_schema"]["fingerprint"] == bybit["schema"]["fingerprint"]

    # Registered research discovery follows the same identity.
    registered = await market.canonical_datasets(schema_id="funding_rate", testing=True)
    assert len(registered) == 2
    opened = market.open(Path(bybit_registered["storage_root"]))
    assert opened.schema().names[-4:] == [
        "funding_rate",
        "mark_price",
        "index_price",
        "next_funding_timestamp_ns",
    ]
    assert opened.scan(columns=["funding_rate"]).collect().height == 3


@pytest.mark.asyncio
async def test_open_interest_and_liquidation_examples_publish_typed_columns(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, example("open_interest.toml"), executable=engine)
    await service.register_schema(workspace, example("liquidation.toml"), executable=engine)
    service.register_custom_profile(
        workspace, example("bybit.perpetual.linear.open_interest.toml"), executable=engine
    )
    service.register_custom_profile(
        workspace, example("bybit.perpetual.linear.liquidation.toml"), executable=engine
    )

    open_interest = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.open_interest",
        recording_name="oi.csv",
        content=OPEN_INTEREST_BYBIT_CSV,
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=21,
        dataset_id=121,
        format="csv",
        header=False,
    )
    receipt = await workflow.execute_job(workspace, open_interest, executable=engine)
    assert receipt["events_written"] == 2
    assert open_interest["profile"]["id"] == "bybit.perpetual.linear.open_interest"
    assert open_interest["plan"]["columns"][0]["extract"]["kind"] == "source"

    liquidation = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.liquidation",
        recording_name="liq.jsonl",
        content=LIQUIDATION_BYBIT_JSONL,
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=22,
        dataset_id=122,
        format="jsonl",
        header=None,
    )
    await workflow.execute_job(workspace, liquidation, executable=engine)

    market = MarketData(root=workspace.root, data_root=workspace.data_root)
    found = {item.data_type for item in market.discover(scope="all")}
    assert found == {"custom"}
    oi_dataset = market.open(Path(receipt["dataset_root"]))
    batch = next(oi_dataset.batches(columns=["open_interest", "quantity_unit"]))
    rows = batch.to_pydict()
    assert [str(value) for value in rows["open_interest"]] == [
        "123456.789000000000000000",
        "123500.000000000000000000",
    ]
    assert rows["quantity_unit"] == ["contracts", "contracts"]

    liq_path = next(
        Path(item["storage_root"])
        for item in await publication_service.find_publications(workspace, schema_id="liquidation")
    )
    liq = market.open(liq_path)
    frame = liq.scan(
        columns=["side", "execution_price", "quantity", "liquidation_identifier"]
    ).collect()
    assert frame["side"].to_list() == ["buy", "sell"]
    assert [str(value) for value in frame["quantity"].to_list()] == [
        "2.500000000000000000",
        "10.000000000000000000",
    ]
    assert frame["liquidation_identifier"].to_list() == ["L-1001", None]


# -----------------------------------------------------------------------------
# Integrity policy, multiple files and recovery
# -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_integrity_policy_fails_or_degrades_with_counted_violations(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, example("funding_rate.toml"), executable=engine)
    service.register_custom_profile(
        workspace, example("bybit.perpetual.linear.funding_rate.toml"), executable=engine
    )
    body = (
        "fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime\n"
        "1700000000000,0.0001,65000.5,64990.25,1700028800000\n"
        "1699999999000,0.0002,65001.5,64991.25,1700028800000\n"
        "1700000005000,not-a-decimal,65002.5,64992.25,1700028800000\n"
    )
    prepared = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.funding_rate",
        recording_name="funding_bad.csv",
        content=body,
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=31,
        dataset_id=131,
        format="csv",
        header=True,
    )

    with pytest.raises(FinThesisError, match="integrity policy"):
        await workflow.execute_job(workspace, prepared, executable=engine)
    assert not await disk(os.path.exists, prepared["output"]["dataset_path"])
    assert not await disk(os.path.exists, prepared["output"]["staging_path"])

    degrade_rule: dict[str, object] = {
        "action": "degrade",
        "max_count": 8,
        "max_rate": None,
        "minimum_samples": 0,
        "windows": {},
    }
    degrade: dict[str, object] = {
        name: dict(degrade_rule)
        for name in (
            "parse_failure",
            "invalid_record",
            "sequence_gap",
            "timestamp_regression",
            "missing_snapshot",
            "invalid_book",
            "transformation_failure",
        )
    }
    degraded = override_job(prepared, integrity_policy={"enabled": True, **degrade})
    receipt = await workflow.execute_job(workspace, degraded, executable=engine)
    assert receipt["events_written"] == 1
    assert receipt["integrity_status"] == "degraded"
    publication = (
        await publication_service.find_publications(workspace, schema_id="funding_rate")
    )[0]
    assert publication["integrity_status"] == "degraded"
    async with database_connection(database_dsn(workspace.root)) as connection:
        cursor = await connection.execute(
            "SELECT evidence FROM canonical_datasets WHERE id=?", (publication["dataset_id"],)
        )
        row = await cursor.fetchone()
        assert row is not None
        evidence = row[0]
    metrics = evidence["processing_metrics"]
    assert metrics["records_read"] == 3
    assert metrics["accepted_records"] == 1
    assert metrics["rejected_records"] == 2
    observations = metrics["observations"]
    assert observations["timestamp_regression"]["violations"] == 1
    assert observations["invalid_record"]["violations"] == 1
    assert observations["parse_failure"]["violations"] == 0
    evaluation = evidence["integrity_evaluation"]
    # Tolerated violations within max_count degrade the publication without
    # recording threshold violations; exceeding the threshold records them.
    assert evaluation["status"] == "degraded"
    assert evaluation["violations"] == []
    assert evaluation["total_policy_violations"] == 0


@pytest.mark.asyncio
async def test_multiple_files_recovery_and_changed_physical_evidence(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, example("funding_rate.toml"), executable=engine)
    service.register_custom_profile(
        workspace, example("bybit.perpetual.linear.funding_rate.toml"), executable=engine
    )
    rows = ["fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime"]
    for index in range(120):
        rows.append(
            f"{1_700_000_000_000 + index * 1000},0.{index:018},65000.{index},64990.{index},1700028800000"
        )
    prepared = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.funding_rate",
        recording_name="funding_many.csv",
        content="\n".join(rows) + "\n",
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=41,
        dataset_id=141,
        format="csv",
        header=True,
    )
    small = override_job(
        prepared,
        resources={
            **prepared["job"]["resources"],
            "parquet": {"row_group_target_bytes": 512, "file_target_bytes": 2048},
        },
    )
    dataset_root = Path(small["output"]["dataset_path"])
    operation = workspace.runs_dir / "interrupted-normalization"
    operation.mkdir(parents=True)
    job_path = operation / "job.json"
    job_path.write_text(json.dumps(small["job"]), encoding="utf-8")
    response = supervised(
        [str(engine), "--canonical-normalize", str(job_path)], cwd=workspace.root, timeout=600
    )
    payload = json.loads(response.stdout)
    assert payload["status"] == "complete", payload
    assert payload["files_written"] > 1
    assert await disk(os.path.isdir, dataset_root)
    assert await publication_service.find_publications(workspace) == []

    # Interrupted registration recovers from retained Engine evidence.
    recovered = await workflow.recover_registration(workspace, small, executable=engine)
    assert recovered["registration"]["publication"] == "registered"
    publications = await publication_service.find_publications(workspace, schema_id="funding_rate")
    assert len(publications) == 1
    publication = publications[0]
    assert publication["files_written"] == payload["files_written"]
    assert len(publication["files"]) == payload["files_written"]
    assert sum(file["rows"] for file in publication["files"]) == 120
    assert sum(file["row_groups"] for file in publication["files"]) > 1

    # Re-running recovery is idempotent.
    repeated = await workflow.recover_registration(workspace, small, executable=engine)
    assert repeated["registration"]["publication"] == "reused"
    assert repeated["registration"]["dataset_id"] == recovered["registration"]["dataset_id"]
    async with database_connection(database_dsn(workspace.root)) as connection:
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_datasets")
        assert (await cursor.fetchone()) == (1,)
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_dataset_files")
        assert (await cursor.fetchone()) == (payload["files_written"],)
        cursor = await connection.execute("SELECT COUNT(*) FROM canonical_dataset_inputs")
        assert (await cursor.fetchone()) == (1,)

    # Changed physical evidence is rejected before touching the registry.
    target = dataset_root / publication["files"][0]["relative_path"]
    original = target.read_bytes()
    target.write_bytes(original + b"\x00")
    with pytest.raises(FinThesisError, match="Engine verification"):
        await workflow.recover_registration(workspace, small, executable=engine)
    target.write_bytes(original)
    manifest = dataset_root / "manifest.json"
    saved_manifest = manifest.read_bytes()
    manifest.unlink()
    with pytest.raises(FinThesisError, match="No committed publication manifest"):
        await workflow.recover_registration(workspace, small, executable=engine)
    manifest.write_bytes(saved_manifest)


@pytest.mark.asyncio
async def test_conflicting_or_misdirected_evidence_is_rejected(
    workspace: ProjectPaths, engine: Path
) -> None:
    ids = await instruments(workspace)
    await service.register_schema(workspace, example("funding_rate.toml"), executable=engine)
    service.register_custom_profile(
        workspace, example("bybit.perpetual.linear.funding_rate.toml"), executable=engine
    )
    prepared = await prepare_example_dataset(
        workspace,
        engine,
        profile="bybit.perpetual.linear.funding_rate",
        recording_name="funding_small.csv",
        content=(
            "fundingTime,fundingRate,markPrice,indexPrice,nextFundingTime\n"
            "1700000000000,0.0001,65000.5,64990.25,1700028800000\n"
        ),
        instrument_id=ids["bybit.BTCUSDT"],
        job_id=51,
        dataset_id=151,
        format="csv",
        header=True,
    )
    receipt = await workflow.execute_job(workspace, prepared, executable=engine)
    with pytest.raises(FinThesisError, match="schema identity"):
        publication_service.check_evidence(
            {
                "registration_version": 1,
                "schema_version": 1,
                "operation": "normalize_custom",
                "kind": "canonical_custom_publication",
                "verified": True,
                "canonical_schema": {
                    "id": "funding_rate",
                    "version": 1,
                    "fingerprint": "0" * 64,
                },
            },
            prepared,
        )
    with pytest.raises(FinThesisError, match="stream identity"):
        publication_service.check_evidence(
            {
                "registration_version": 1,
                "schema_version": 1,
                "operation": "normalize_custom",
                "kind": "canonical_custom_publication",
                "verified": True,
                "canonical_schema": prepared["job"]["canonical_schema"],
                "normalization_profile": prepared["profile"],
                "input": {
                    "sha256": prepared["recording"]["sha256"],
                    "path": prepared["recording"]["path"],
                },
                "stream": {
                    **prepared["stream"],
                    "symbol": "OTHERUSDT",
                },
            },
            prepared,
        )
    # A re-registered identical publication is idempotent.
    verified = supervised(
        [str(engine), "--canonical-verify", receipt["dataset_root"]], cwd=workspace.root
    )
    evidence = json.loads(verified.stdout)
    repeated = await publication_service.register_publication(
        workspace, evidence, prepared=prepared
    )
    assert repeated["publication"] == "reused"


# -----------------------------------------------------------------------------
# Configuration-only acceptance test
# -----------------------------------------------------------------------------

ACCEPTANCE_SCHEMA_ID = "orbital_pulse_reading"


def test_acceptance_schema_name_is_absent_from_source_tree() -> None:
    for directory in ("engine", "forge", "studio"):
        for path in (ROOT / directory).rglob("*"):
            if not path.is_file() or path.suffix not in {".rs", ".py", ".ts", ".tsx"}:
                continue
            if path.name == Path(__file__).name:
                continue
            assert ACCEPTANCE_SCHEMA_ID not in path.read_text(encoding="utf-8", errors="ignore"), (
                path
            )


@pytest.mark.asyncio
async def test_new_schema_published_from_configuration_after_compile(
    workspace: ProjectPaths, engine: Path
) -> None:
    """The acceptance test: a schema never present in source code."""
    ids = await instruments(workspace)
    schema_text = f'''schema_version = 1

[schema]
id = "{ACCEPTANCE_SCHEMA_ID}"
version = 1
description = "A canonical observation defined entirely by configuration"

[[fields]]
name = "pulse_strength"
type = "decimal"
precision = 38
scale = 12
nullable = false
positive = true
unit = "ratio"

[[fields]]
name = "harmonic_mode"
type = "enum"
values = ["stable", "resonant"]
nullable = false

[[fields]]
name = "probe_voltage"
type = "float64"
nullable = true
unit = "millivolt"

[[fields]]
name = "emitter_label"
type = "string"
nullable = true
'''
    profile_text = f'''schema_version = 2
kind = "canonical_profile"
id = "bybit.perpetual.linear.{ACCEPTANCE_SCHEMA_ID}"
format_code = "bybit-{ACCEPTANCE_SCHEMA_ID}-v1"
exchange = "bybit"
instrument_type = "perpetual"
market_category = "linear"

[source]
container = "plain"
format = "jsonl"
ordering = "chronological"

[normalization]
target = "custom"
canonical_schema = "{ACCEPTANCE_SCHEMA_ID}@1"
timestamp_encoding = "milliseconds"
null_values = ["", "null"]
trim = true

[normalization.mapping]
event_timestamp_ns = "observedAt"
pulse_strength = "strength"
harmonic_mode = "mode"
probe_voltage = "voltage_mv"
emitter_label = "emitter"
'''
    schema = await service.register_schema(workspace, schema_text, executable=engine)
    profile = service.register_custom_profile(workspace, profile_text, executable=engine)
    assert schema["reference"] == f"{ACCEPTANCE_SCHEMA_ID}@1"
    recording = recording_file(
        workspace,
        "orbital.jsonl",
        '{"observedAt":1700000000000,"strength":"1.25","mode":"stable","voltage_mv":3.3,"emitter":"A"}\n'
        '{"observedAt":1700000600000,"strength":"0.000000000125","mode":"resonant","emitter":null}\n',
    )
    registered = await workflow.register_recording(
        workspace, path=recording, instrument_id=ids["bybit.ETHUSDT"], format="jsonl"
    )
    prepared = await workflow.prepare_job(
        workspace,
        profile_id=f"bybit.perpetual.linear.{ACCEPTANCE_SCHEMA_ID}",
        recording_id=registered.id,
        job_id=61,
        dataset_id=161,
        executable=engine,
    )
    assert prepared["profile"]["fingerprint"] == profile["fingerprint"]
    receipt = await workflow.execute_job(workspace, prepared, executable=engine)
    assert receipt["events_written"] == 2
    assert receipt["integrity_status"] == "ok"
    assert receipt["schema"]["id"] == ACCEPTANCE_SCHEMA_ID

    market = MarketData(root=workspace.root, data_root=workspace.data_root)
    publications = await market.canonical_datasets(schema_id=ACCEPTANCE_SCHEMA_ID, testing=True)
    assert len(publications) == 1
    assert publications[0]["profile"]["fingerprint"] == profile["fingerprint"]
    dataset = market.discover(scope="all").one()
    schema = dataset.schema()
    assert str(schema.field("pulse_strength").type) == "decimal128(38, 12)"
    assert str(schema.field("harmonic_mode").type) == "string"
    assert str(schema.field("probe_voltage").type) == "double"
    assert str(schema.field("emitter_label").type) == "string"

    batch = next(
        dataset.batches(
            columns=["pulse_strength", "harmonic_mode", "probe_voltage", "emitter_label"]
        )
    )
    rows = batch.to_pydict()
    assert [format(value, "f") for value in rows["pulse_strength"]] == [
        "1.250000000000",
        "0.000000000125",
    ]
    assert rows["harmonic_mode"] == ["stable", "resonant"]
    assert rows["probe_voltage"] == [3.3, None]
    assert rows["emitter_label"] == ["A", None]

    frame = (
        dataset.scan(columns=["instrument_id", "pulse_strength", "harmonic_mode"])
        .filter(__import__("polars").col("harmonic_mode") == "resonant")
        .collect()
    )
    assert frame.height == 1
    assert format(frame["pulse_strength"].to_list()[0], "f") == "0.000000000125"
    assert frame["instrument_id"].to_list() == [ids["bybit.ETHUSDT"]]


# -----------------------------------------------------------------------------
# CLI and registry boundaries
# -----------------------------------------------------------------------------


def test_cli_schema_family_end_to_end(
    workspace: ProjectPaths,
    engine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from forge.cli.main import main

    ids = asyncio.run(instruments(workspace))
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace.root))
    monkeypatch.setenv("FINTHESIS_ENGINE_BINARY", str(engine))
    schema_file = workspace.root / "funding_rate.toml"
    schema_file.write_text(example("funding_rate.toml"), encoding="utf-8")
    profile_file = workspace.root / "bybit.perpetual.linear.funding_rate.toml"
    profile_file.write_text(example("bybit.perpetual.linear.funding_rate.toml"), encoding="utf-8")

    assert main(["--json", "schema", "validate", "--file", str(schema_file)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True
    assert payload["schema"]["id"] == "funding_rate"
    validation = service.validate_schema_text(
        workspace, example("funding_rate.toml"), executable=engine
    )
    summary = validation.require_valid("funding_rate example")
    assert payload["schema"]["fingerprint"] == summary.fingerprint

    invalid = workspace.root / "bad.toml"
    invalid.write_text(
        'schema_version = 1\n[schema]\nid = "bad_id"\nversion = 1\n', encoding="utf-8"
    )
    assert main(["--json", "schema", "validate", "--file", str(invalid)]) == 1
    diagnostics = json.loads(capsys.readouterr().out)
    assert diagnostics["valid"] is False
    assert diagnostics["issues"][0]["code"] == "empty_schema"

    assert main(["schema", "register", "--file", str(schema_file), "--testing"]) == 0
    capsys.readouterr()
    assert main(["schema", "profile", "validate", "--file", str(profile_file)]) == 0
    capsys.readouterr()
    assert main(["schema", "profile", "register", "--file", str(profile_file)]) == 0
    capsys.readouterr()

    recording = recording_file(workspace, "cli_funding.csv", FUNDING_BYBIT_CSV)
    assert (
        main(
            [
                "--json",
                "schema",
                "recording",
                "register",
                "--file",
                str(recording),
                "--instrument",
                str(ids["bybit.BTCUSDT"]),
                "--format",
                "csv",
                "--header",
                "--testing",
            ]
        )
        == 0
    )
    recording_payload = json.loads(capsys.readouterr().out)
    recording_id = recording_payload["recording"]["id"]
    assert main(["schema", "recording", "list", "--testing"]) == 0
    capsys.readouterr()

    assert (
        main(
            [
                "schema",
                "normalize",
                "run",
                "--profile",
                "bybit.perpetual.linear.funding_rate",
                "--recording",
                str(recording_id),
                "--job-id",
                "71",
                "--dataset-id",
                "171",
                "--testing",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["--json", "schema", "datasets", "--schema", "funding_rate", "--testing"]) == 0
    datasets = json.loads(capsys.readouterr().out)
    assert len(datasets["publications"]) == 1
    assert datasets["publications"][0]["rows"] == 3
    assert main(["--json", "schema", "versions", "funding_rate"]) == 0
    versions = json.loads(capsys.readouterr().out)
    assert [item["version"] for item in versions["versions"]] == [1]
    assert main(["--json", "schema", "export", "funding_rate@1"]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert exported["content"] == example("funding_rate.toml")


@pytest.mark.asyncio
async def test_registry_boundaries_remain_unchanged(workspace: ProjectPaths, engine: Path) -> None:
    await service.register_schema(workspace, example("funding_rate.toml"), executable=engine)
    async with database_connection(database_dsn(workspace.root)) as connection:
        cursor = await connection.execute("SELECT id FROM catalog_exchanges WHERE code='bybit'")
        row = await cursor.fetchone()
        assert row is not None
        # Built-in dataset registry still rejects the custom category.
        with pytest.raises(sqlite3.IntegrityError):
            await connection.execute(
                """INSERT INTO historical_datasets
                   (exchange_id,data_type,start_timestamp_ns,end_timestamp_ns,storage_format,status,operation)
                   VALUES (?, 'custom', 1, 2, 'parquet', 'pending', 'normalize')""",
                (int(row[0]),),
            )
        cursor = await connection.execute("SELECT COUNT(*) FROM historical_datasets")
        assert (await cursor.fetchone()) == (0,)
