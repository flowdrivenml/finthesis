"""Homogeneous chronological merge of compatible custom canonical datasets.

Merge inputs must share the canonical schema fingerprint and are pinned by
registry dataset id and manifest digest. The Engine verifies every committed
input, merges deterministically and publishes one verified publication; Forge
persists the resulting evidence and merge lineage.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from forge.canonical import service
from forge.canonical.engine import engine_binary, run_engine_async
from forge.canonical.publications import check_evidence, register_publication
from forge.canonical.workflow import (
    FORMAT_NAME,
    allocate_identity,
    clear_stale_staging,
    invalid,
    read_engine_output,
)
from forge.historical.archives.storage.files import disk
from forge.historical.engine.managed import checksum
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.paths import ProjectPaths


async def prepare_merge_job(
    paths: ProjectPaths,
    *,
    dataset_ids: list[int],
    job_id: int | None = None,
    dataset_id: int | None = None,
    instrument_namespace: str = "local",
    dataset_name: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile a pinned homogeneous merge over registered custom publications.

    Every input must share the canonical schema fingerprint. Inputs are pinned
    by registry dataset id and manifest digest; the Engine re-verifies the
    committed bytes during the merge.
    """
    if (job_id is None) != (dataset_id is None):
        raise invalid("Supply both job_id and dataset_id, or neither.")
    if len(set(dataset_ids)) != len(dataset_ids):
        raise invalid("Select each dataset once.")
    if len(dataset_ids) < 2:
        raise invalid("Homogeneous merge requires at least two registered publications.")
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            allocated_job, allocated_dataset = job_id, dataset_id
            if allocated_job is None:
                allocated_job = await allocate_identity(connection, "job")
                allocated_dataset = await allocate_identity(connection, "dataset")
            inputs: list[dict[str, Any]] = []
            schema: dict[str, Any] | None = None
            for dataset_id_value in dataset_ids:
                cursor = await connection.execute(
                    """SELECT canonical_schema_id,canonical_schema_version,
                              canonical_schema_fingerprint,manifest_sha256,storage_root,
                              instrument_namespace,rows
                       FROM canonical_datasets WHERE id=? AND status='complete'""",
                    (dataset_id_value,),
                )
                row = await cursor.fetchone()
                if row is None:
                    raise invalid(
                        f"Dataset {dataset_id_value} is not a registered custom publication."
                    )
                if row[0] is None or row[2] is None:
                    raise invalid(f"Dataset {dataset_id_value} has no canonical schema identity.")
                evidence_cursor = await connection.execute(
                    "SELECT evidence FROM canonical_datasets WHERE id=?",
                    (dataset_id_value,),
                )
                evidence_row = await evidence_cursor.fetchone()
                retained = evidence_row[0] if evidence_row else None
                if isinstance(retained, str):
                    retained = json.loads(retained)
                document: object = None
                if isinstance(retained, dict):
                    schema_evidence = cast(dict[str, object], retained).get("canonical_schema")
                    if isinstance(schema_evidence, dict):
                        document = cast(dict[str, object], schema_evidence).get("document")
                if document is None:
                    raise invalid(f"Dataset {dataset_id_value} has no retained schema document.")
                if schema is None:
                    schema = {
                        "id": str(row[0]),
                        "version": int(row[1]),
                        "fingerprint": str(row[2]),
                        "document": document,
                    }
                elif (
                    schema["id"] != str(row[0])
                    or schema["version"] != int(row[1])
                    or schema["fingerprint"] != str(row[2])
                ):
                    raise invalid(
                        f"Dataset {dataset_id_value} declares canonical schema {row[0]}@{row[1]}; "
                        f"all merge inputs must share {schema['id']}@{schema['version']}."
                    )
                inputs.append(
                    {
                        "path": str(row[4]),
                        "manifest_sha256": str(row[3]),
                        "dataset_id": dataset_id_value,
                    }
                )
    assert schema is not None
    name = dataset_name or f"{schema['id']}-merge-{allocated_dataset}"
    if not FORMAT_NAME.fullmatch(name):
        raise invalid(f"Invalid dataset_name {name!r}.")
    staging = paths.datasets_dir / f".{name}.staging"
    dataset = paths.datasets_dir / name
    if dataset.exists():
        raise invalid(f"Output path already exists for dataset '{name}'.")
    await disk(clear_stale_staging, paths, staging, dataset)
    if staging.exists():
        raise invalid(f"Staging path already exists for dataset '{name}'.")
    default_resources, _policy = await disk(service.runtime_defaults, paths)
    document = {
        "protocol_version": 1,
        "kind": "canonical_custom_merge",
        "job_id": allocated_job,
        "dataset_id": allocated_dataset,
        "instrument_namespace": instrument_namespace,
        "canonical_schema": schema,
        "inputs": inputs,
        "output": {"staging_path": str(staging), "dataset_path": str(dataset)},
        "resources": default_resources,
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    return {
        "merge": document,
        "merge_sha256": hashlib.sha256(encoded).hexdigest(),
        "schema": schema,
        "inputs": inputs,
        "output": {
            "dataset_name": name,
            "staging_path": str(staging),
            "dataset_path": str(dataset),
        },
        "identities_allocated": job_id is None,
    }


async def execute_merge(
    paths: ProjectPaths,
    prepared: dict[str, Any],
    *,
    executable: Path | None = None,
    limit: float = 3600,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the managed Engine merge and register the verified publication."""
    if progress is not None:
        progress("preparing Engine execution")
    operation = paths.runs_dir / f"canonical-merge-{uuid4().hex}"
    operation.mkdir(parents=True, exist_ok=False)
    document_path = operation / "merge.json"
    encoded = json.dumps(prepared["merge"], sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != prepared["merge_sha256"]:
        raise invalid("Prepared merge changed after preparation.")
    document_path.write_bytes(json.dumps(prepared["merge"], indent=2).encode())
    binary = engine_binary(paths, executable)
    pinned = operation / binary.name
    await disk(shutil.copyfile, binary, pinned)
    await disk(pinned.chmod, 0o755)
    if await disk(checksum, pinned) != await disk(checksum, binary):
        raise invalid("Managed Engine changed during merge preparation.")
    if progress is not None:
        progress("executing canonical merge")
    _, stdout, stderr = await run_engine_async(
        paths,
        ["--canonical-merge", str(document_path)],
        executable=pinned,
        limit=limit,
        directory=operation,
        log_prefix="canonical-merge",
    )
    payload = read_engine_output(stdout or stderr, "custom canonical merge")
    (operation / "response.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if payload.get("status") != "complete":
        error = payload.get("error")
        message = str(cast(dict[str, object], error).get("message", "unknown error"))
        raise invalid(f"Custom canonical merge failed: {message}")
    evidence = check_evidence(payload.get("registration_evidence"), prepared)
    if progress is not None:
        progress("registering canonical publication")
    receipt = {
        "operation": "merge_custom",
        "job_id": prepared["merge"]["job_id"],
        "engine_dataset_id": prepared["merge"]["dataset_id"],
        "dataset_root": prepared["output"]["dataset_path"],
        "dataset_name": prepared["output"]["dataset_name"],
        "schema": prepared["schema"],
        "profile": {"id": "homogeneous-merge", "fingerprint": prepared["schema"]["fingerprint"]},
        "merge_inputs": prepared["inputs"],
        "events_written": evidence["events_written"],
        "files_written": evidence["files_written"],
        "start_timestamp_ns": evidence.get("start_timestamp_ns"),
        "end_timestamp_ns": evidence.get("end_timestamp_ns"),
        "integrity_status": evidence.get("integrity_status"),
        "manifest_sha256": evidence.get("manifest_sha256"),
        "operation_directory": str(operation),
        "recovery": False,
    }
    registration = await register_publication(
        paths, evidence, prepared={**prepared, "receipt": receipt}
    )
    receipt["registration"] = registration
    (operation / "execution.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return receipt


async def recover_merge(
    paths: ProjectPaths,
    prepared: dict[str, Any],
    *,
    executable: Path | None = None,
    limit: float = 600,
) -> dict[str, Any]:
    """Register an already committed merge from retained Engine evidence."""
    root = Path(prepared["output"]["dataset_path"])
    staging = Path(prepared["output"]["staging_path"])
    if not (root / "manifest.json").is_file():
        raise invalid(f"No committed merge manifest is available at {root}.")
    await disk(clear_stale_staging, paths, staging, root)
    binary = engine_binary(paths, executable)
    code, stdout, stderr = await run_engine_async(
        paths,
        ["--canonical-verify", str(root)],
        executable=binary,
        limit=limit,
        log_prefix="canonical-verify",
    )
    if code:
        raise invalid(f"Engine verification of {root} failed: {(stdout or stderr)[-512:]}")
    evidence = check_evidence(
        read_engine_output(stdout or stderr, "custom canonical merge verification"), prepared
    )
    receipt = {
        "operation": "merge_custom",
        "job_id": prepared["merge"]["job_id"],
        "engine_dataset_id": prepared["merge"]["dataset_id"],
        "dataset_root": str(root),
        "schema": prepared["schema"],
        "profile": {"id": "homogeneous-merge", "fingerprint": prepared["schema"]["fingerprint"]},
        "events_written": evidence["events_written"],
        "files_written": evidence["files_written"],
        "integrity_status": evidence.get("integrity_status"),
        "manifest_sha256": evidence.get("manifest_sha256"),
        "recovery": True,
    }
    registration = await register_publication(
        paths, evidence, prepared={**prepared, "receipt": receipt}
    )
    receipt["registration"] = registration
    return receipt
