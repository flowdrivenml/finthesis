"""Custom canonical normalization and merging: recordings, jobs, execution.

Forge selects registered inputs, pins schema and profile fingerprints, invokes
the managed Rust Engine and persists the Engine's authoritative registration
evidence in SQLite. The Engine owns every market-data responsibility: raw
recording inspection and hashing, parsing, normalization, physical publication
and verification. Forge reads configuration documents, manifests of Engine
responses and control-plane metadata only.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from forge.canonical import service
from forge.canonical.publications import check_evidence, register_publication
from forge.historical.archives.storage.acquire import root_key
from forge.historical.archives.storage.files import contained, disk
from forge.historical.engine.managed import checksum, supervised
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.sqlite import AsyncConnection, TupleRow, json_text
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

FORMAT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def invalid(message: str) -> FinThesisError:
    return FinThesisError(message)


# -----------------------------------------------------------------------------
# Engine-backed recording inspection
# -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Recording:
    id: int
    exchange: str
    instrument_id: int
    relative_path: str
    path: Path
    sha256: str
    size_bytes: int
    format: str
    container: str
    member: str | None
    header: bool | None
    delimiter: str | None
    description: str | None
    columns: list[str]

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["path"] = str(self.path)
        return value


def _resolve_recording_path(paths: ProjectPaths, path: Path) -> Path:
    candidate = Path(path).expanduser()
    return (
        (paths.root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    )


def _unsafe_recording(candidate: Path) -> bool:
    return candidate.is_symlink() or not candidate.is_file()


def inspect_recording_with_engine(
    paths: ProjectPaths,
    path: Path,
    *,
    format: str,
    container: str,
    member: str | None,
    header: bool | None,
    delimiter: str | None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Ask the Engine for authoritative recording evidence.

    The Engine reads the raw bytes: it hashes the complete stream and samples
    a bounded structure prefix. Forge performs no payload I/O.
    """
    binary = service.engine_binary(paths, executable)
    request = {
        "path": str(path),
        "format": format,
        "container": container,
        "member": member,
        "header": header,
        "delimiter": delimiter,
    }
    with tempfile.TemporaryDirectory(prefix="finthesis-recording-") as temporary:
        request_path = Path(temporary) / "request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        response = supervised(
            [str(binary), "--canonical-recording-inspect", str(request_path)],
            cwd=paths.root,
            timeout=600,
        )
    payload = _read_engine_output(response.stdout, "recording inspection")
    if not payload.get("valid"):
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(cast(dict[str, object], error).get("message", "unknown error"))
        else:
            message = str(error)
        raise invalid(f"Recording inspection failed: {message}")
    evidence = cast(dict[str, Any], payload["evidence"])
    for key in ("sha256", "size_bytes", "columns"):
        if key not in evidence:
            raise invalid("Recording inspection evidence is incomplete.")
    if evidence["path"] != str(path):
        raise invalid("Recording inspection evidence points at a different file.")
    return evidence


async def instrument_identity(
    connection: AsyncConnection[TupleRow], instrument_id: int
) -> dict[str, Any]:
    cursor = await connection.execute(
        """SELECT i.id, i.symbol, i.instrument_type, i.market_category,
                  e.code AS exchange, i.exchange_id
           FROM catalog_instruments i
           JOIN catalog_exchanges e ON e.id = i.exchange_id
           WHERE i.id = ?""",
        (instrument_id,),
    )
    row = await cursor.fetchone()
    if row is None:
        raise invalid(
            f"Instrument {instrument_id} is not registered in the catalogue. "
            "Register the instrument and exchange before normalizing custom observations."
        )
    return {
        "id": int(row[0]),
        "symbol": str(row[1]),
        "instrument_type": str(row[2]),
        "market_category": str(row[3]),
        "exchange": str(row[4]),
        "exchange_id": int(row[5]),
    }


async def recording_row(
    connection: AsyncConnection[TupleRow], raw_root: Path, recording_id: int
) -> Recording:
    cursor = await connection.execute(
        """SELECT id,exchange,instrument_id,relative_path,sha256,size_bytes,format,
                  container,member,header,delimiter,description,evidence
           FROM canonical_recordings WHERE id = ?""",
        (recording_id,),
    )
    row = await cursor.fetchone()
    if row is None:
        raise invalid(f"Recording {recording_id} is not registered.")
    evidence = cast(dict[str, Any] | None, row[12])
    columns = cast(list[str], (evidence or {}).get("columns") or [])
    return Recording(
        id=int(row[0]),
        exchange=str(row[1]),
        instrument_id=int(row[2]),
        relative_path=str(row[3]),
        path=contained(raw_root, str(row[3])),
        sha256=str(row[4]),
        size_bytes=int(row[5]),
        format=str(row[6]),
        container=str(row[7]),
        member=cast(str | None, row[8]),
        header=None if row[9] is None else bool(row[9]),
        delimiter=cast(str | None, row[10]),
        description=cast(str | None, row[11]),
        columns=[str(column) for column in columns],
    )


async def recordings(paths: ProjectPaths) -> list[dict[str, Any]]:
    raw_root = paths.raw_dir.resolve()
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            """SELECT id,exchange,instrument_id,relative_path,sha256,size_bytes,format,
                      container,member,header,delimiter,description,evidence
               FROM canonical_recordings ORDER BY id"""
        )
        rows = await cursor.fetchall()
    values: list[dict[str, Any]] = []
    for row in rows:
        evidence = cast(dict[str, Any] | None, row[12])
        values.append(
            Recording(
                id=int(row[0]),
                exchange=str(row[1]),
                instrument_id=int(row[2]),
                relative_path=str(row[3]),
                path=contained(raw_root, str(row[3])),
                sha256=str(row[4]),
                size_bytes=int(row[5]),
                format=str(row[6]),
                container=str(row[7]),
                member=cast(str | None, row[8]),
                header=None if row[9] is None else bool(row[9]),
                delimiter=cast(str | None, row[10]),
                description=cast(str | None, row[11]),
                columns=[str(c) for c in cast(list[str], (evidence or {}).get("columns") or [])],
            ).as_dict()
        )
    return values


async def register_recording(
    paths: ProjectPaths,
    *,
    path: Path,
    instrument_id: int,
    format: str,
    container: str = "plain",
    member: str | None = None,
    header: bool | None = None,
    delimiter: str | None = None,
    description: str | None = None,
    executable: Path | None = None,
) -> Recording:
    """Register a user-provided recording under its immutable interpretation identity.

    The Engine produces the content fingerprint and structure evidence in one
    read. Repeating an identical registration returns the existing row; the
    same bytes with a different financial identity or interpretation are a
    distinct recording, never a silent reuse.
    """
    if format not in {"csv", "jsonl"}:
        raise invalid('Recording format must be "csv" or "jsonl".')
    if container not in service.CONTAINERS:
        raise invalid(
            f"Recording container must be one of {', '.join(sorted(service.CONTAINERS))}."
        )
    if format == "csv" and header is None:
        raise invalid("CSV recordings require header = true or false.")
    if format == "jsonl" and (header is not None or delimiter is not None):
        raise invalid("JSONL recordings do not accept header or delimiter.")
    if delimiter is not None and (len(delimiter) != 1 or not delimiter.isascii()):
        raise invalid("Recording delimiter must be a single ASCII character.")
    if container in {"zip", "tar_gzip"} and (member is None or not member.strip()):
        raise invalid("Archive recordings require an explicit member name.")
    if container == "plain" and member is not None:
        raise invalid("A plain recording does not select an archive member.")
    if description is not None and len(description) > 1024:
        raise invalid("Recording description must not exceed 1024 characters.")
    raw_root = paths.raw_dir.resolve()
    candidate = await disk(_resolve_recording_path, paths, path)
    if await disk(_unsafe_recording, candidate):
        raise invalid(f"Recording must be a regular file: {candidate}")
    if not candidate.is_relative_to(raw_root):
        raise invalid(
            f"Recording must be stored inside the managed raw directory {raw_root}: {candidate}"
        )
    relative = str(candidate.relative_to(raw_root))
    contained(raw_root, relative)
    evidence = await disk(
        inspect_recording_with_engine,
        paths,
        candidate,
        format=format,
        container=container,
        member=member,
        header=header,
        delimiter=delimiter,
        executable=executable,
    )
    size_bytes, sha256 = int(evidence["size_bytes"]), str(evidence["sha256"])
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            instrument = await instrument_identity(connection, instrument_id)
            cursor = await connection.execute(
                """SELECT id FROM canonical_recordings
                   WHERE storage_root_key=? AND relative_path=? AND sha256=?
                     AND exchange=? AND instrument_id=? AND format=? AND container=?
                     AND COALESCE(member,'')=? AND COALESCE(header,-1)=?
                     AND COALESCE(delimiter,'')=?""",
                (
                    root_key(raw_root),
                    relative,
                    sha256,
                    instrument["exchange"],
                    instrument["id"],
                    format,
                    container,
                    member or "",
                    -1 if header is None else int(header),
                    delimiter or "",
                ),
            )
            existing = await cursor.fetchone()
            if existing is not None:
                return await recording_row(connection, raw_root, int(existing[0]))
            inserted = await connection.execute(
                """INSERT INTO canonical_recordings
                   (exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
                    format,container,member,header,delimiter,description,evidence)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   RETURNING id""",
                (
                    instrument["exchange"],
                    instrument_id,
                    root_key(raw_root),
                    relative,
                    sha256,
                    size_bytes,
                    format,
                    container,
                    member,
                    header,
                    delimiter,
                    description,
                    json_text(evidence),
                ),
            )
            row = await inserted.fetchone()
            assert row is not None
            return await recording_row(connection, raw_root, int(row[0]))


# -----------------------------------------------------------------------------
# Internal identity allocation
# -----------------------------------------------------------------------------


async def allocate_identity(connection: AsyncConnection[TupleRow], kind: str) -> int:
    cursor = await connection.execute(
        "UPDATE canonical_id_sequences SET next_value=next_value+1 WHERE name=? RETURNING next_value-1",
        (kind,),
    )
    row = await cursor.fetchone()
    if row is None:
        raise invalid(f"Identity sequence {kind!r} is not initialized.")
    return int(row[0])


# -----------------------------------------------------------------------------
# Job preparation
# -----------------------------------------------------------------------------


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug or "dataset"


def _clear_stale_staging(paths: ProjectPaths, staging: Path, dataset: Path) -> None:
    """A staging directory is owned scratch: a crash may leave one behind and
    a committed dataset never lives there."""
    if staging.exists() and staging.parent == dataset.parent and not dataset.exists():
        shutil.rmtree(staging, ignore_errors=True)


async def prepare_job(
    paths: ProjectPaths,
    *,
    profile_id: str,
    recording_id: int,
    job_id: int | None = None,
    dataset_id: int | None = None,
    instrument_namespace: str = "local",
    dataset_name: str | None = None,
    stream_id: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile a pinned custom canonical job for one registered recording.

    Internal identities are allocated automatically when not supplied.
    """
    if (job_id is None) != (dataset_id is None):
        raise invalid("Supply both job_id and dataset_id, or neither.")
    if not instrument_namespace.strip():
        raise invalid("instrument_namespace must not be empty.")
    profile_info = service.find_profile(paths, profile_id)
    profile_text = service.read_profile_file(Path(profile_info["location"]))
    validation = service.validate_custom_profile(
        paths, profile_text, expected_id=profile_id, executable=executable
    )
    profile = profile_info["path"]
    schema = service.find_installed(
        paths, profile["schema_id"], profile["schema_version"], executable=executable
    )
    raw_root = paths.raw_dir.resolve()
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            recording = await recording_row(connection, raw_root, recording_id)
            instrument = await instrument_identity(connection, recording.instrument_id)
            allocated_job, allocated_dataset = job_id, dataset_id
            if allocated_job is None:
                allocated_job = await allocate_identity(connection, "job")
                allocated_dataset = await allocate_identity(connection, "dataset")
    assert allocated_job is not None and allocated_dataset is not None

    if instrument["exchange"] != profile["exchange"]:
        raise invalid(
            f"Instrument {instrument['id']} belongs to exchange '{instrument['exchange']}', "
            f"but profile '{profile_id}' declares '{profile['exchange']}'."
        )
    if (
        instrument["instrument_type"] != profile["instrument_type"]
        or instrument["market_category"] != profile["market_category"]
    ):
        raise invalid(
            f"Instrument {instrument['id']} is {instrument['instrument_type']}."
            f"{instrument['market_category']}, but profile '{profile_id}' declares "
            f"{profile['instrument_type']}.{profile['market_category']}."
        )
    if recording.format != profile["source"]["format"]:
        raise invalid(
            f"Recording format '{recording.format}' differs from profile source.format "
            f"'{profile['source']['format']}'."
        )
    if recording.container != profile["source"]["container"]:
        raise invalid(
            f"Recording container '{recording.container}' differs from profile source.container "
            f"'{profile['source']['container']}'."
        )
    if (
        recording.header is not None
        and profile["source"]["header"] is not None
        and recording.header != profile["source"]["header"]
    ):
        raise invalid("Recording header setting contradicts the profile source.header.")
    if not await disk(Path.is_file, recording.path):
        raise invalid(f"Registered recording file is missing: {recording.path}")

    resolved_stream_id = stream_id or (
        f"{profile['exchange']}.{profile['instrument_type']}.{profile['market_category']}."
        f"{instrument['symbol']}.{profile['schema_id']}"
    )
    name = dataset_name or (
        f"{profile['schema_id']}-{profile['exchange']}-{_slug(instrument['symbol'])}-{allocated_job}"
    )
    if not FORMAT_NAME.fullmatch(name):
        raise invalid(f"Invalid dataset_name {name!r}.")
    staging = paths.datasets_dir / f".{name}.staging"
    dataset = paths.datasets_dir / name
    if dataset.exists():
        raise invalid(f"Output path already exists for dataset '{name}'.")
    _clear_stale_staging(paths, staging, dataset)
    if staging.exists():
        raise invalid(f"Staging path already exists for dataset '{name}'.")
    header_columns = recording.columns if recording.format == "csv" and recording.header else []
    job = service.build_job_document(
        paths=paths,
        profile=profile,
        schema=schema,
        profile_fingerprint=validation["fingerprint"],
        job_id=allocated_job,
        dataset_id=allocated_dataset,
        instrument_namespace=instrument_namespace,
        stream={
            "exchange": profile["exchange"],
            "instrument_id": instrument["id"],
            "symbol": instrument["symbol"],
            "stream_id": resolved_stream_id,
        },
        source={
            "path": str(recording.path),
            "member": recording.member,
            "header": profile["source"]["header"],
            "delimiter": profile["source"]["delimiter"],
            "input_sha256": recording.sha256,
            "input_size_bytes": recording.size_bytes,
        },
        output={"staging_path": str(staging), "dataset_path": str(dataset)},
    )
    plan = service.validate_job_document(paths, job, executable=executable)
    if not plan.get("valid"):
        issues = "; ".join(service.engine_issue_messages(plan))
        raise invalid(f"Custom normalization plan is invalid: {issues}")
    planned = plan["plan"]
    if planned["profile"]["fingerprint"] != validation["fingerprint"]:
        raise invalid("Engine plan profile fingerprint differs from the validated profile.")
    if planned["canonical_schema"]["fingerprint"] != schema.fingerprint:
        raise invalid("Engine plan canonical schema fingerprint differs from the installed schema.")
    encoded = json.dumps(job, sort_keys=True, separators=(",", ":")).encode()
    return {
        "job": job,
        "job_sha256": hashlib.sha256(encoded).hexdigest(),
        "schema": {
            "id": schema.id,
            "version": schema.version,
            "fingerprint": schema.fingerprint,
            "description": schema.description,
            "columns": [column.model_dump() for column in schema.summary.columns],
        },
        "profile": {"id": profile["id"], "fingerprint": validation["fingerprint"]},
        "recording": recording.as_dict(),
        "instrument": instrument,
        "stream": job["stream"],
        "output": {
            "dataset_name": name,
            "staging_path": str(staging),
            "dataset_path": str(dataset),
        },
        "plan": planned,
        "header_check": {"checked": bool(header_columns), "columns": header_columns},
        "identities_allocated": job_id is None,
    }


def override_job(prepared: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """Derive a prepared job with modified fields (test and recovery helper)."""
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
# Execution
# -----------------------------------------------------------------------------


def _read_engine_output(output: str, subject: str) -> dict[str, Any]:
    text = output.strip()
    if not text:
        raise invalid(f"Engine returned no output for {subject}.")
    try:
        value = json.loads(text)
    except ValueError:
        for line in reversed(text.splitlines()):
            if line.lstrip().startswith("{"):
                try:
                    value = json.loads(line)
                    break
                except ValueError:
                    continue
        else:
            raise invalid(f"Engine returned invalid JSON for {subject}: {text[-512:]}") from None
    if not isinstance(value, dict):
        raise invalid(f"Engine returned an unexpected response for {subject}.")
    return cast(dict[str, Any], value)


async def execute_job(
    paths: ProjectPaths,
    prepared: dict[str, Any],
    *,
    executable: Path | None = None,
    limit: float = 3600,
) -> dict[str, Any]:
    """Run the managed Engine and register the verified publication."""
    operation = paths.runs_dir / f"canonical-normalize-{uuid4().hex}"
    operation.mkdir(parents=True, exist_ok=False)
    job_path = operation / "job.json"
    encoded = json.dumps(prepared["job"], sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != prepared["job_sha256"]:
        raise invalid("Prepared job changed after preparation.")
    job_path.write_bytes(json.dumps(prepared["job"], indent=2).encode())
    binary = service.engine_binary(paths, executable)
    pinned = operation / binary.name
    shutil.copyfile(binary, pinned)
    pinned.chmod(0o755)
    if checksum(pinned) != checksum(binary):
        raise invalid("Managed Engine changed during execution preparation.")
    response = supervised(
        [str(pinned), "--canonical-normalize", str(job_path)], cwd=paths.root, timeout=limit
    )
    payload = _read_engine_output(response.stdout, "custom canonical normalization")
    (operation / "response.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if payload.get("status") != "complete":
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(cast(dict[str, object], error).get("message", "unknown error"))
        else:
            message = str(error)
        raise invalid(f"Custom canonical normalization failed: {message}")
    evidence = check_evidence(payload.get("registration_evidence"), prepared)
    receipt = {
        "operation": "normalize_custom",
        "job_id": prepared["job"]["job_id"],
        "engine_dataset_id": prepared["job"]["dataset_id"],
        "dataset_root": prepared["output"]["dataset_path"],
        "dataset_name": prepared["output"]["dataset_name"],
        "schema": prepared["schema"],
        "profile": prepared["profile"],
        "stream": prepared["stream"],
        "recording": prepared["recording"],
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


async def recover_registration(
    paths: ProjectPaths,
    prepared: dict[str, Any],
    *,
    executable: Path | None = None,
    limit: float = 600,
) -> dict[str, Any]:
    """Register an already published destination from retained Engine evidence.

    Recovery never reruns normalization: the Engine re-verifies the committed
    directory and the retained evidence is registered. A stale staging
    directory left by an interrupted run is owned scratch and is removed.
    """
    root = Path(prepared["output"]["dataset_path"])
    staging = Path(prepared["output"]["staging_path"])
    if not (root / "manifest.json").is_file():
        raise invalid(f"No committed publication manifest is available at {root}.")
    _clear_stale_staging(paths, staging, root)
    binary = service.engine_binary(paths, executable)
    response = supervised(
        [str(binary), "--canonical-verify", str(root)], cwd=paths.root, timeout=limit
    )
    if response.returncode:
        raise invalid(f"Engine verification of {root} failed: {response.stdout[-512:]}")
    evidence = check_evidence(
        _read_engine_output(response.stdout, "custom canonical verification"), prepared
    )
    receipt = {
        "operation": "normalize_custom",
        "job_id": prepared["job"]["job_id"],
        "engine_dataset_id": prepared["job"]["dataset_id"],
        "dataset_root": str(root),
        "schema": prepared["schema"],
        "profile": prepared["profile"],
        "stream": prepared["stream"],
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


# -----------------------------------------------------------------------------
# Homogeneous merge
# -----------------------------------------------------------------------------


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
                document = (
                    retained.get("canonical_schema", {}).get("document")
                    if isinstance(retained, dict)
                    else None
                )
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
    _clear_stale_staging(paths, staging, dataset)
    if staging.exists():
        raise invalid(f"Staging path already exists for dataset '{name}'.")
    default_resources, _policy = service.runtime_defaults(paths)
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
) -> dict[str, Any]:
    """Run the managed Engine merge and register the verified publication."""
    operation = paths.runs_dir / f"canonical-merge-{uuid4().hex}"
    operation.mkdir(parents=True, exist_ok=False)
    document_path = operation / "merge.json"
    encoded = json.dumps(prepared["merge"], sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(encoded).hexdigest() != prepared["merge_sha256"]:
        raise invalid("Prepared merge changed after preparation.")
    document_path.write_bytes(json.dumps(prepared["merge"], indent=2).encode())
    binary = service.engine_binary(paths, executable)
    pinned = operation / binary.name
    shutil.copyfile(binary, pinned)
    pinned.chmod(0o755)
    if checksum(pinned) != checksum(binary):
        raise invalid("Managed Engine changed during merge preparation.")
    response = supervised(
        [str(pinned), "--canonical-merge", str(document_path)], cwd=paths.root, timeout=limit
    )
    payload = _read_engine_output(response.stdout, "custom canonical merge")
    (operation / "response.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if payload.get("status") != "complete":
        error = payload.get("error")
        message = str(cast(dict[str, object], error).get("message", "unknown error"))
        raise invalid(f"Custom canonical merge failed: {message}")
    evidence = check_evidence(payload.get("registration_evidence"), prepared)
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
    _clear_stale_staging(paths, staging, root)
    binary = service.engine_binary(paths, executable)
    response = supervised(
        [str(binary), "--canonical-verify", str(root)], cwd=paths.root, timeout=limit
    )
    if response.returncode:
        raise invalid(f"Engine verification of {root} failed: {response.stdout[-512:]}")
    evidence = check_evidence(
        _read_engine_output(response.stdout, "custom canonical merge verification"), prepared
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
