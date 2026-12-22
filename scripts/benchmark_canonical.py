"""Measure Forge-side custom canonical workflow durations on a disposable registry.

Run with a compiled Engine binary:

    FINTHESIS_ENGINE_BINARY=target/release/finthesis-normalize \
        uv run --project forge --locked python scripts/benchmark_canonical.py --records 50000

The script creates a temporary workspace and testing registry, never touches a
production database, and prints JSON with measured durations.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

from forge.canonical import merge as merge_service
from forge.canonical import publications as publication_service
from forge.canonical import service, workflow
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    database_environment,
)
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.testing import testing_dsn
from forge.shared.paths import ProjectPaths

SCHEMA = """schema_version = 1

[schema]
id = "bench_observation"
version = 1

[[fields]]
name = "value"
type = "decimal"
precision = 38
scale = 18
nullable = false

[[fields]]
name = "label"
type = "string"
nullable = true
"""

PROFILE = """schema_version = 2
kind = "canonical_profile"
id = "bybit.perpetual.linear.bench_observation"
format_code = "bybit-bench-v1"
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
canonical_schema = "bench_observation@1"
timestamp_encoding = "milliseconds"
null_values = [""]
trim = true

[normalization.mapping]
event_timestamp_ns = "t"
value = "v"
label = "l"
"""


def recording_body(records: int, offset: int) -> str:
    lines = ["t,v,l"]
    for index in range(records):
        lines.append(
            f"{1_700_000_000_000 + (index + offset) * 1000},0.{index:018},label-{index}"
        )
    return "\n".join(lines) + "\n"


async def measure(records: int, iterations: int) -> dict[str, Any]:
    binary = os.environ.get("FINTHESIS_ENGINE_BINARY")
    if not binary or not Path(binary).is_file():
        raise SystemExit(
            "Set FINTHESIS_ENGINE_BINARY to a compiled finthesis-normalize binary."
        )
    executable = Path(binary)
    root = Path(tempfile.mkdtemp(prefix="finthesis-canonical-benchmark-"))
    try:
        workspace = root / "workspace"
        (workspace / "forge").mkdir(parents=True)
        (workspace / "engine").mkdir()
        (workspace / "forge/pyproject.toml").write_text(
            '[project]\nname = "finthesis"\n', encoding="utf-8"
        )
        paths = ProjectPaths.resolve(root=workspace)
        migrate_testing_database(dsn=testing_dsn(workspace), project_root=workspace)
        with database_environment(testing=True):
            return await run_stages(paths, executable, records, iterations)
    finally:
        shutil.rmtree(root, ignore_errors=True)


async def run_stages(
    paths: ProjectPaths, executable: Path, records: int, iterations: int
) -> dict[str, Any]:
    workspace = paths.root
    if True:
        async with database_connection(database_dsn(workspace)) as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    "SELECT id FROM catalog_exchanges WHERE code='bybit'"
                )
                row = await cursor.fetchone()
                assert row is not None
                cursor = await connection.execute(
                    """INSERT INTO catalog_instruments
                       (exchange_id,symbol,instrument_type,market_category)
                       VALUES (?,?,?,?) RETURNING id""",
                    (int(row[0]), "BTCUSDT", "perpetual", "linear"),
                )
                instrument = await cursor.fetchone()
                assert instrument is not None
                instrument_id = int(instrument[0])
        await service.register_schema(paths, SCHEMA, executable=executable)
        service.register_custom_profile(paths, PROFILE, executable=executable)

        raw = paths.raw_dir / "recordings"
        raw.mkdir(parents=True)
        results: dict[str, Any] = {
            "records": records,
            "iterations": iterations,
            "stages": {},
        }
        for iteration in range(iterations):
            first = raw / f"a-{iteration}.csv"
            second = raw / f"b-{iteration}.csv"
            first.write_text(recording_body(records // 2, 0), encoding="utf-8")
            second.write_text(recording_body(records // 2, records), encoding="utf-8")

            started = perf_counter()
            recording_a = await workflow.register_recording(
                paths,
                path=first,
                instrument_id=instrument_id,
                format="csv",
                header=True,
            )
            recording_b = await workflow.register_recording(
                paths,
                path=second,
                instrument_id=instrument_id,
                format="csv",
                header=True,
            )
            inspection = perf_counter() - started

            started = perf_counter()
            prepared_a = await workflow.prepare_job(
                paths,
                profile_id="bybit.perpetual.linear.bench_observation",
                recording_id=recording_a.id,
                executable=executable,
            )
            prepared_b = await workflow.prepare_job(
                paths,
                profile_id="bybit.perpetual.linear.bench_observation",
                recording_id=recording_b.id,
                executable=executable,
            )
            preparation = perf_counter() - started

            started = perf_counter()
            receipt_a = await workflow.execute_job(
                paths, prepared_a, executable=executable
            )
            receipt_b = await workflow.execute_job(
                paths, prepared_b, executable=executable
            )
            execution = perf_counter() - started

            # Fresh registration of the same evidence into a second dataset
            # identity measures the SQLite registration path in isolation.
            evidence = json.loads(
                (Path(receipt_a["operation_directory"]) / "response.json").read_text(
                    encoding="utf-8"
                )
            )["registration_evidence"]
            prepared_extra = dict(prepared_a)
            prepared_extra["receipt"] = {**receipt_a, "operation": "normalize_custom"}
            prepared_extra["output"] = {
                "dataset_path": prepared_a["output"]["dataset_path"]
            }
            started = perf_counter()
            await publication_service.register_publication(
                paths, evidence, prepared=prepared_extra
            )
            idempotent = perf_counter() - started

            started = perf_counter()
            merge_prepared = await merge_service.prepare_merge_job(
                paths,
                dataset_ids=[
                    receipt_a["registration"]["dataset_id"],
                    receipt_b["registration"]["dataset_id"],
                ],
                executable=executable,
            )
            merge_receipt = await merge_service.execute_merge(
                paths, merge_prepared, executable=executable
            )
            merge_seconds = perf_counter() - started

            results["stages"] = {
                "recording_registration_seconds": inspection / 2,
                "job_preparation_seconds": preparation / 2,
                "normalize_execute_seconds": execution / 2,
                "idempotent_registration_seconds": idempotent,
                "merge_execute_seconds": merge_seconds,
                "normalize_records_per_second": records / execution,
                "merge_rows": merge_receipt["events_written"],
            }
            results.setdefault("samples", []).append(
                {
                    "recording_registration_seconds": inspection / 2,
                    "job_preparation_seconds": preparation / 2,
                    "normalize_execute_seconds": execution / 2,
                    "idempotent_registration_seconds": idempotent,
                    "merge_execute_seconds": merge_seconds,
                }
            )
        stages = results["stages"]
        samples = results.pop("samples")
        for key in list(stages):
            if key in samples[0]:
                values = sorted(sample[key] for sample in samples)
                stages[key] = values[len(values) // 2]
        results["median_samples"] = len(samples)
        return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=50_000)
    parser.add_argument("--iterations", type=int, default=3)
    arguments = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(measure(arguments.records, arguments.iterations)), indent=2
        )
    )


if __name__ == "__main__":
    main()
