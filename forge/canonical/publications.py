"""Registry persistence for custom canonical publications.

Forge consumes the Engine's authoritative registration evidence and persists
identity, lineage and discovery metadata in single SQLite transactions. Forge
never reads Parquet, hashes outputs or recalculates integrity evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from forge.historical.archives.storage.files import disk
from forge.shared.database.connection import database_connection, database_dsn, database_purpose
from forge.shared.database.sqlite import AsyncConnection, TupleRow, json_text
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

RUN_SUMMARY_LIMIT = 16_384


def invalid(message: str) -> FinThesisError:
    return FinThesisError(message)


def _evidence_table(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise invalid("Missing Engine registration evidence for custom publication.")
    return cast(dict[str, object], value)


def _nested(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise invalid(f"Engine evidence is missing {label}.")
    return cast(dict[str, object], value)


def _decoded(value: object) -> object:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def check_evidence(evidence: object, prepared: dict[str, Any]) -> dict[str, Any]:
    """Bind Engine evidence to the pinned schema, profile and inputs."""
    table = _evidence_table(evidence)
    recording: dict[str, Any] | None = prepared.get("recording")
    stream: dict[str, Any] | None = prepared.get("stream")
    schema_pin: dict[str, Any] = prepared["schema"]
    if (
        table.get("registration_version") != 1
        or table.get("schema_version") != 1
        or table.get("operation") not in {"normalize_custom", "merge_custom"}
        or table.get("kind") != "canonical_custom_publication"
        or table.get("verified") is not True
    ):
        raise invalid("Unsupported or unverified custom canonical registration evidence.")
    schema = _nested(table.get("canonical_schema"), "canonical_schema")
    if (
        schema.get("id") != schema_pin["id"]
        or schema.get("version") != schema_pin["version"]
        or schema.get("fingerprint") != schema_pin["fingerprint"]
    ):
        raise invalid("Custom publication schema identity differs from the pinned schema.")
    profile = table.get("normalization_profile")
    if profile is not None:
        prepared_profile = prepared.get("profile")
        if prepared_profile is None:
            raise invalid("Engine evidence declares a profile the job did not pin.")
        published_profile = _nested(profile, "normalization_profile")
        if (
            published_profile.get("id") != prepared_profile["id"]
            or published_profile.get("fingerprint") != prepared_profile["fingerprint"]
        ):
            raise invalid("Custom publication profile identity differs from the pinned profile.")
    if recording is not None:
        published_input = _nested(table.get("input"), "input")
        if (
            published_input.get("sha256") != recording["sha256"]
            or published_input.get("path") != recording["path"]
        ):
            raise invalid("Custom publication input differs from the registered recording.")
    elif prepared.get("profile") is None and table.get("operation") != "merge_custom":
        raise invalid("Custom publication evidence matches neither a job nor a merge.")
    if stream is not None:
        published_stream = _nested(table.get("stream"), "stream")
        if (
            published_stream.get("exchange") != stream["exchange"]
            or published_stream.get("instrument_id") != stream["instrument_id"]
            or published_stream.get("symbol") != stream["symbol"]
            or published_stream.get("stream_id") != stream["stream_id"]
        ):
            raise invalid("Custom publication stream identity differs from the prepared job.")
    output: dict[str, Any] = prepared["output"]
    if table.get("path") != output["dataset_path"]:
        raise invalid("Custom publication destination differs from the prepared job.")
    files = table.get("files")
    if not isinstance(files, list) or not files:
        raise invalid("Custom publication evidence declares no physical files.")
    events = table.get("events_written")
    if not isinstance(events, int) or events <= 0:
        raise invalid("Custom publication declares no accepted observations.")
    for entry in cast(list[object], table.get("streams") or []):
        if not isinstance(entry, dict):
            raise invalid("Engine evidence declares an invalid stream identity.")
    return table


def _run_summary(evidence: dict[str, Any], receipt: dict[str, Any]) -> str:
    summary = {
        "operation": receipt.get("operation"),
        "dataset_root": receipt.get("dataset_root"),
        "events_written": evidence.get("events_written"),
        "files_written": evidence.get("files_written"),
        "integrity_status": evidence.get("integrity_status"),
        "integrity_evaluation": evidence.get("integrity_evaluation"),
        "canonical_schema": receipt.get("schema"),
        "profile": receipt.get("profile"),
        "recovery": receipt.get("recovery", False),
    }
    text = json.dumps(summary, sort_keys=True, allow_nan=False)
    if len(text) > RUN_SUMMARY_LIMIT:
        return text[:RUN_SUMMARY_LIMIT]
    return text


async def record_execution_run(
    paths: ProjectPaths,
    connection: AsyncConnection[TupleRow],
    evidence: dict[str, Any],
    receipt: dict[str, Any],
) -> str:
    """Record one completed canonical execution in the shared run history."""
    operation = receipt["operation"]
    database_operation = "normalize" if operation == "normalize_custom" else "merge"
    prefix = "normalize" if database_operation == "normalize" else "merge"
    action = "canonical-normalize" if database_operation == "normalize" else "canonical-merge"
    if receipt.get("recovery"):
        run_id = f"{prefix}-recovery-{uuid4().hex}"
    else:
        run_id = f"{prefix}-execute-{uuid4().hex}"
    identity = await connection.execute(
        "SELECT database_id FROM forge_meta_database_identity LIMIT 1"
    )
    row = await identity.fetchone()
    if row is None:
        raise invalid("Registry identity is unavailable for execution history.")
    artifact_root = str(receipt.get("operation_directory") or receipt["dataset_root"])
    summary = _run_summary(evidence, receipt)
    await connection.execute(
        """INSERT INTO historical_execution_runs
           (run_id,operation,action,database_purpose,database_id,started_at,finished_at,
            status,summary,artifact_root)
           VALUES (?,?,?,?,?,utc_now(),utc_now(),'completed',?,?)""",
        (
            run_id,
            database_operation,
            action,
            database_purpose(),
            str(row[0]),
            summary,
            artifact_root,
        ),
    )
    return run_id


async def register_publication(
    paths: ProjectPaths, evidence: dict[str, Any], *, prepared: dict[str, Any]
) -> dict[str, Any]:
    """Persist Engine evidence in one registry transaction, idempotently."""
    recording: dict[str, Any] | None = prepared.get("recording")
    instrument: dict[str, Any] | None = prepared.get("instrument")
    stream: dict[str, Any] | None = prepared.get("stream")
    schema: dict[str, Any] = prepared["schema"]
    # Homogeneous merges have no source profile: their publication profile
    # identity is the merge operation bound to the shared schema fingerprint.
    profile: dict[str, Any] = prepared.get("profile") or {
        "id": "homogeneous-merge",
        "fingerprint": schema["fingerprint"],
    }
    operation = "normalize" if evidence["operation"] == "normalize_custom" else "merge"
    storage_root = await disk(lambda: str(Path(str(evidence["path"])).resolve()))
    manifest_sha256 = str(evidence["manifest_sha256"])
    merge_inputs = cast(list[dict[str, Any]], evidence.get("merge_inputs") or [])
    if operation == "merge" and not merge_inputs:
        raise invalid("Merge registration evidence declares no merge inputs.")
    if operation == "normalize" and (recording is None or instrument is None or stream is None):
        raise invalid("Normalization registration requires the pinned job identity.")
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            cursor = await connection.execute(
                """SELECT id,canonical_schema_fingerprint,profile_fingerprint,instrument_id
                   FROM canonical_datasets WHERE storage_root=? AND manifest_sha256=?""",
                (storage_root, manifest_sha256),
            )
            existing = await cursor.fetchone()
            if existing is not None:
                dataset_id = int(existing[0])
                if (
                    str(existing[1]) != schema["fingerprint"]
                    or str(existing[2]) != profile["fingerprint"]
                ):
                    raise invalid(
                        "Registered custom publication identity conflicts with the supplied evidence."
                    )
                if (
                    existing[3] is not None
                    and instrument is not None
                    and int(existing[3]) != instrument["id"]
                ):
                    raise invalid(
                        "Registered custom publication identity conflicts with the supplied evidence."
                    )
                files = await _file_ids(connection, dataset_id)
                return {
                    "dataset_id": dataset_id,
                    "files": files,
                    "publication": "reused",
                }
            if instrument is not None:
                conflict = await connection.execute(
                    """SELECT id FROM canonical_datasets
                       WHERE instrument_id=? AND engine_dataset_id=?""",
                    (instrument["id"], str(evidence["dataset_id"])),
                )
            else:
                conflict = await connection.execute(
                    "SELECT id FROM canonical_datasets WHERE engine_dataset_id=?",
                    (str(evidence["dataset_id"]),),
                )
            if await conflict.fetchone() is not None:
                raise invalid(
                    "A different custom publication already uses this engine dataset identity."
                )
            inserted = await connection.execute(
                """INSERT INTO canonical_datasets
                   (canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
                    profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,
                    stream_id,instrument_namespace,start_timestamp_ns,end_timestamp_ns,
                    rows,files_written,storage_root,manifest_path,manifest_sha256,
                    integrity_status,operation,engine_job_id,engine_dataset_id,evidence)
                   VALUES (?,?,?,?,?,'custom',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   RETURNING id""",
                (
                    schema["id"],
                    schema["version"],
                    schema["fingerprint"],
                    profile["id"],
                    profile["fingerprint"],
                    instrument["id"] if instrument else None,
                    instrument["exchange_id"] if instrument else None,
                    stream["stream_id"] if stream else None,
                    evidence.get("instrument_namespace"),
                    evidence["start_timestamp_ns"],
                    evidence["end_timestamp_ns"],
                    evidence["events_written"],
                    evidence["files_written"],
                    storage_root,
                    evidence["manifest_path"],
                    manifest_sha256,
                    evidence["integrity_status"],
                    operation,
                    evidence["job_id"],
                    str(evidence["dataset_id"]),
                    json_text(evidence),
                ),
            )
            row = await inserted.fetchone()
            assert row is not None
            dataset_id = int(row[0])
            files: dict[str, int] = {}
            for file in cast(list[dict[str, Any]], evidence["files"]):
                file_row = await connection.execute(
                    """INSERT INTO canonical_dataset_files
                       (dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
                        start_timestamp_ns,end_timestamp_ns)
                       VALUES (?,?,?,?,?,?,?,?)
                       RETURNING id""",
                    (
                        dataset_id,
                        file["path"],
                        file["sha256"],
                        file["size_bytes"],
                        file["rows"],
                        file["row_groups"],
                        file.get("start_timestamp_ns"),
                        file.get("end_timestamp_ns"),
                    ),
                )
                file_id = await file_row.fetchone()
                assert file_id is not None
                files[str(file["path"])] = int(file_id[0])
            if recording is not None:
                await connection.execute(
                    """INSERT INTO canonical_dataset_inputs(dataset_id,recording_id,input_sha256)
                       VALUES (?,?,?)""",
                    (dataset_id, recording["id"], recording["sha256"]),
                )
            if operation == "merge":
                for input in merge_inputs:
                    input_dataset_id = input.get("dataset_id")
                    if not isinstance(input_dataset_id, int) or input_dataset_id <= 0:
                        raise invalid(
                            "Merge evidence must echo the registry dataset identifier of every input."
                        )
                    if input_dataset_id == dataset_id:
                        raise invalid("A merge cannot consume its own output.")
                    exists = await connection.execute(
                        """SELECT manifest_sha256 FROM canonical_datasets WHERE id=?""",
                        (input_dataset_id,),
                    )
                    registered = await exists.fetchone()
                    if registered is None:
                        raise invalid(f"Merge input dataset {input_dataset_id} is not registered.")
                    if str(registered[0]) != input.get("manifest_sha256"):
                        raise invalid(
                            f"Merge input dataset {input_dataset_id} changed since preparation."
                        )
                    await connection.execute(
                        """INSERT INTO canonical_dataset_merge_inputs
                           (dataset_id,input_dataset_id,input_manifest_sha256,input_rows)
                           VALUES (?,?,?,?)""",
                        (
                            dataset_id,
                            input_dataset_id,
                            input["manifest_sha256"],
                            input["rows"],
                        ),
                    )
            await record_execution_run(paths, connection, evidence, prepared["receipt"])
    return {"dataset_id": dataset_id, "files": files, "publication": "registered"}


async def _file_ids(connection: AsyncConnection[TupleRow], dataset_id: int) -> dict[str, int]:
    cursor = await connection.execute(
        "SELECT id,relative_path FROM canonical_dataset_files WHERE dataset_id=? ORDER BY relative_path",
        (dataset_id,),
    )
    return {str(path): int(file_id) for file_id, path in await cursor.fetchall()}


PUBLICATION_COLUMNS = """
    id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
    profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
    instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
    storage_root,manifest_path,manifest_sha256,integrity_status,operation,status,
    created_at,schema_description
"""


async def find_publications(
    paths: ProjectPaths,
    *,
    schema_id: str | None = None,
    schema_version: int | None = None,
    schema_fingerprint: str | None = None,
    instrument_id: int | None = None,
    exchange: str | None = None,
    profile_id: str | None = None,
    operation: str | None = None,
    start_ns: int | None = None,
    end_ns: int | None = None,
    include_files: bool = True,
) -> list[dict[str, Any]]:
    """Browse registered custom canonical publications without reading Parquet.

    Filters support canonical schema identity (id, version, fingerprint),
    instrument, exchange, profile, operation and a half-open interval
    overlap on the observed timestamps.
    """
    query = f"""
        SELECT {PUBLICATION_COLUMNS}
        FROM canonical_publications
        WHERE status='complete'
          AND (? IS NULL OR canonical_schema_id=?)
          AND (? IS NULL OR canonical_schema_version=?)
          AND (? IS NULL OR canonical_schema_fingerprint=?)
          AND (? IS NULL OR instrument_id=?)
          AND (? IS NULL OR exchange_id=(SELECT id FROM catalog_exchanges WHERE code=?))
          AND (? IS NULL OR profile_id=?)
          AND (? IS NULL OR operation=?)
          AND (? IS NULL OR end_timestamp_ns>?)
          AND (? IS NULL OR start_timestamp_ns<?)
        ORDER BY start_timestamp_ns, id
    """
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            query,
            (
                schema_id,
                schema_id,
                schema_version,
                schema_version,
                schema_fingerprint,
                schema_fingerprint,
                instrument_id,
                instrument_id,
                exchange,
                exchange,
                profile_id,
                profile_id,
                operation,
                operation,
                start_ns,
                start_ns,
                end_ns,
                end_ns,
            ),
        )
        rows = await cursor.fetchall()
        publications: list[dict[str, Any]] = []
        for row in rows:
            dataset_id = int(row[0])
            files: list[dict[str, Any]] = []
            if include_files:
                file_cursor = await connection.execute(
                    """SELECT id,relative_path,sha256,size_bytes,rows,row_groups,
                              start_timestamp_ns,end_timestamp_ns
                       FROM canonical_dataset_files WHERE dataset_id=? ORDER BY relative_path""",
                    (dataset_id,),
                )
                for file in await file_cursor.fetchall():
                    files.append(
                        {
                            "file_id": int(file[0]),
                            "relative_path": str(file[1]),
                            "path": str(Path(str(row[15])) / str(file[1])),
                            "sha256": str(file[2]),
                            "size_bytes": int(file[3]),
                            "rows": int(file[4]),
                            "row_groups": int(file[5]),
                            "start_timestamp_ns": file[6],
                            "end_timestamp_ns": file[7],
                        }
                    )
            publications.append(
                {
                    "dataset_id": dataset_id,
                    "canonical_schema": {
                        "id": str(row[1]),
                        "version": int(row[2]),
                        "fingerprint": str(row[3]),
                        "description": row[22],
                    },
                    "profile": {"id": str(row[4]), "fingerprint": str(row[5])},
                    "data_type": str(row[6]),
                    "instrument_id": row[7],
                    "exchange_id": row[8],
                    "stream_id": row[9],
                    "instrument_namespace": row[10],
                    "operation": str(row[19]),
                    "start_timestamp_ns": row[11],
                    "end_timestamp_ns": row[12],
                    "rows": int(row[13]),
                    "files_written": int(row[14]),
                    "storage_root": str(row[15]),
                    "manifest_path": str(row[16]),
                    "manifest_sha256": str(row[17]),
                    "integrity_status": str(row[18]),
                    "status": str(row[20]),
                    "created_at": row[21],
                    "files": files,
                }
            )
    return publications


async def unified_publications(
    paths: ProjectPaths,
    *,
    data_type: str | None = None,
    instrument_id: int | None = None,
    start_ns: int | None = None,
    end_ns: int | None = None,
) -> list[dict[str, Any]]:
    """Browse built-in and custom canonical publications through one view."""
    query = """
        SELECT registry,dataset_id,publication_id,schema_id,schema_version,
               schema_fingerprint,operation,data_type,instrument_id,exchange_id,
               stream_id,instrument_namespace,start_timestamp_ns,end_timestamp_ns,
               rows,files_written,storage_root,manifest_path,manifest_sha256,
               integrity_status,status,created_at
        FROM dataset_publications_unified
        WHERE status='complete'
          AND (? IS NULL OR data_type=?)
          AND (? IS NULL OR instrument_id=?)
          AND (? IS NULL OR end_timestamp_ns IS NULL OR end_timestamp_ns>?)
          AND (? IS NULL OR start_timestamp_ns IS NULL OR start_timestamp_ns<?)
        ORDER BY COALESCE(start_timestamp_ns, 0), dataset_id, publication_id
    """
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            query,
            (
                data_type,
                data_type,
                instrument_id,
                instrument_id,
                start_ns,
                start_ns,
                end_ns,
                end_ns,
            ),
        )
        rows = await cursor.fetchall()
    keys = (
        "registry",
        "dataset_id",
        "publication_id",
        "schema_id",
        "schema_version",
        "schema_fingerprint",
        "operation",
        "data_type",
        "instrument_id",
        "exchange_id",
        "stream_id",
        "instrument_namespace",
        "start_timestamp_ns",
        "end_timestamp_ns",
        "rows",
        "files_written",
        "storage_root",
        "manifest_path",
        "manifest_sha256",
        "integrity_status",
        "status",
        "created_at",
    )
    return [dict(zip(keys, row, strict=True)) for row in rows]


async def merge_lineage(paths: ProjectPaths, dataset_id: int) -> list[dict[str, Any]]:
    """Registered merge inputs of one canonical publication."""
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            """SELECT input_dataset_id,input_manifest_sha256,input_rows
               FROM canonical_dataset_merge_inputs WHERE dataset_id=? ORDER BY input_dataset_id""",
            (dataset_id,),
        )
        rows = await cursor.fetchall()
    return [
        {
            "input_dataset_id": int(row[0]),
            "input_manifest_sha256": str(row[1]),
            "input_rows": int(row[2]),
        }
        for row in rows
    ]


async def publication_integrity(paths: ProjectPaths, dataset_id: int) -> dict[str, Any]:
    """Integrity outcome retained from the Engine evidence of one publication."""
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            """SELECT id,integrity_status,evidence->'$.integrity_evaluation',
                      evidence->'$.processing_metrics',rows,files_written
               FROM canonical_datasets WHERE id=?""",
            (dataset_id,),
        )
        row = await cursor.fetchone()
    if row is None:
        raise invalid(f"Custom dataset {dataset_id} is not registered.")
    evaluation = row[2]
    metrics = row[3]
    if isinstance(evaluation, str):
        evaluation = json.loads(evaluation)
    if isinstance(metrics, str):
        metrics = json.loads(metrics)
    evaluation = cast(dict[str, Any], evaluation or {})
    metrics = cast(dict[str, Any], metrics or {})
    return {
        "dataset_id": int(row[0]),
        "integrity_status": str(row[1]),
        "evaluation": evaluation,
        "metrics": metrics,
        "rows": int(row[4]),
        "files_written": int(row[5]),
    }


async def publication_lineage(paths: ProjectPaths, dataset_id: int) -> dict[str, Any]:
    """Recording or merge lineage retained for one publication."""
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            """SELECT operation,instrument_id,stream_id,
                      evidence->'$.input',evidence->'$.merge_inputs'
               FROM canonical_datasets WHERE id=?""",
            (dataset_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            raise invalid(f"Custom dataset {dataset_id} is not registered.")
        inputs = await connection.execute(
            """SELECT i.recording_id,r.relative_path,r.sha256,r.instrument_id,r.format
               FROM canonical_dataset_inputs i JOIN canonical_recordings r ON r.id=i.recording_id
               WHERE i.dataset_id=?""",
            (dataset_id,),
        )
        recordings = [
            {
                "recording_id": int(entry[0]),
                "relative_path": str(entry[1]),
                "sha256": str(entry[2]),
                "instrument_id": int(entry[3]),
                "format": str(entry[4]),
            }
            for entry in await inputs.fetchall()
        ]
        merges = await connection.execute(
            """SELECT input_dataset_id,input_manifest_sha256,input_rows
               FROM canonical_dataset_merge_inputs WHERE dataset_id=? ORDER BY input_dataset_id""",
            (dataset_id,),
        )
        merge_inputs = [
            {
                "input_dataset_id": int(entry[0]),
                "input_manifest_sha256": str(entry[1]),
                "input_rows": int(entry[2]),
            }
            for entry in await merges.fetchall()
        ]
    evidence_merges = _decoded(row[4])
    if not isinstance(evidence_merges, list) or not evidence_merges:
        evidence_merges = merge_inputs
    source_recordings: list[dict[str, Any]] = []
    seen_recordings: set[tuple[object, ...]] = set()
    source_publications: list[dict[str, Any]] = []
    seen_publications: set[tuple[object, ...]] = set()
    if isinstance(evidence_merges, list):
        for entry in cast(list[object], evidence_merges):
            if not isinstance(entry, dict):
                continue
            table = cast(dict[str, object], entry)
            for recording in cast(list[object], table.get("recordings") or []):
                if not isinstance(recording, dict):
                    continue
                item = cast(dict[str, object], recording)
                key = (
                    item.get("path"),
                    item.get("sha256"),
                    item.get("format"),
                    item.get("container"),
                    item.get("member"),
                )
                if key in seen_recordings:
                    continue
                seen_recordings.add(key)
                source_recordings.append(dict(item))
            for publication in cast(list[object], table.get("source_publications") or []):
                if not isinstance(publication, dict):
                    continue
                item = cast(dict[str, object], publication)
                key = (item.get("path"), item.get("manifest_sha256"))
                if key in seen_publications:
                    continue
                seen_publications.add(key)
                source_publications.append(dict(item))
    return {
        "dataset_id": dataset_id,
        "operation": str(row[0]),
        "instrument_id": row[1],
        "stream_id": row[2],
        "input": _decoded(row[3]),
        "merge_inputs": evidence_merges,
        "recordings": recordings,
        "source_recordings": source_recordings,
        "source_publications": source_publications,
        "merge_lineage": merge_inputs,
    }
