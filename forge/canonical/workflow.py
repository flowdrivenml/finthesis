"""End-to-end custom canonical normalization: recordings, jobs, publication.

Forge selects registered inputs, pins schema and profile fingerprints, invokes
the managed Rust Engine and persists the Engine's authoritative registration
evidence in SQLite. Forge never scans Parquet, hashes outputs, reconstructs
physical schemas or recalculates integrity evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from forge.canonical import service
from forge.historical.archives.storage.acquire import root_key
from forge.historical.archives.storage.files import contained, disk, fingerprint
from forge.historical.engine.managed import checksum, supervised
from forge.historical.profiles.source_sample import inspect_source
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.sqlite import AsyncConnection, TupleRow, json_text
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

FORMAT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def invalid(message: str) -> FinThesisError:
    return FinThesisError(message)


# -----------------------------------------------------------------------------
# Registered user recordings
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

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["path"] = str(self.path)
        return value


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
) -> Recording:
    """Register a user-provided recording inside the managed raw directory."""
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
    size_bytes, sha256 = await disk(fingerprint, candidate)
    async with database_connection(database_dsn(paths.root)) as connection:
        async with connection.transaction():
            instrument = await instrument_identity(connection, instrument_id)
            cursor = await connection.execute(
                """SELECT id FROM canonical_recordings
                   WHERE storage_root_key=? AND relative_path=? AND sha256=?""",
                (root_key(raw_root), relative, sha256),
            )
            existing = await cursor.fetchone()
            if existing is not None:
                return await recording_row(connection, raw_root, int(existing[0]))
            inserted = await connection.execute(
                """INSERT INTO canonical_recordings
                   (exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
                    format,container,member,header,delimiter,description)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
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
                ),
            )
            row = await inserted.fetchone()
            assert row is not None
            return await recording_row(connection, raw_root, int(row[0]))


def _resolve_recording_path(paths: ProjectPaths, path: Path) -> Path:
    candidate = Path(path).expanduser()
    return (
        (paths.root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    )


def _unsafe_recording(candidate: Path) -> bool:
    return candidate.is_symlink() or not candidate.is_file()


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
                  container,member,header,delimiter,description
           FROM canonical_recordings WHERE id = ?""",
        (recording_id,),
    )
    row = await cursor.fetchone()
    if row is None:
        raise invalid(f"Recording {recording_id} is not registered.")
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
    )


async def recordings(paths: ProjectPaths) -> list[dict[str, Any]]:
    raw_root = paths.raw_dir.resolve()
    async with database_connection(database_dsn(paths.root)) as connection:
        cursor = await connection.execute(
            """SELECT id,exchange,instrument_id,relative_path,sha256,size_bytes,format,
                      container,member,header,delimiter,description
               FROM canonical_recordings ORDER BY id"""
        )
        rows = await cursor.fetchall()
    values: list[dict[str, Any]] = []
    for row in rows:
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
            ).as_dict()
        )
    return values


# -----------------------------------------------------------------------------
# Job preparation
# -----------------------------------------------------------------------------


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug or "dataset"


async def prepare_job(
    paths: ProjectPaths,
    *,
    profile_id: str,
    recording_id: int,
    job_id: int,
    dataset_id: int,
    instrument_namespace: str = "local",
    dataset_name: str | None = None,
    stream_id: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile a pinned custom canonical job for one registered recording."""
    if job_id <= 0 or dataset_id <= 0:
        raise invalid("job_id and dataset_id must be positive integers.")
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
        recording = await recording_row(connection, raw_root, recording_id)
        instrument = await instrument_identity(connection, recording.instrument_id)

    if recording.exchange != profile["exchange"] or instrument["exchange"] != profile["exchange"]:
        raise invalid(
            f"Recording exchange '{recording.exchange}' (instrument '{instrument['exchange']}') "
            f"differs from profile exchange '{profile['exchange']}'."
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
        f"{profile['schema_id']}-{profile['exchange']}-{_slug(instrument['symbol'])}-{job_id}"
    )
    if not FORMAT_NAME.fullmatch(name):
        raise invalid(f"Invalid dataset_name {name!r}.")
    staging = paths.datasets_dir / f".{name}.staging"
    dataset = paths.datasets_dir / name
    if staging.exists() or dataset.exists():
        raise invalid(f"Output path already exists for dataset '{name}'.")
    job = service.build_job_document(
        paths=paths,
        profile=profile,
        schema=schema,
        profile_fingerprint=validation["fingerprint"],
        job_id=job_id,
        dataset_id=dataset_id,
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
    header_check = _check_csv_header(recording, profile["source"]["header"])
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
        "header_check": header_check,
    }


def _check_csv_header(recording: Recording, header: bool | None) -> dict[str, Any]:
    """Bounded preview of CSV header columns for configuration feedback."""
    if recording.format != "csv" or header is not True:
        return {"checked": False, "columns": []}
    try:
        sample = inspect_source(recording.path, recording.member, True, rows=1)
    except (OSError, ValueError) as error:
        return {"checked": False, "columns": [], "reason": str(error)}
    if sample.layout != "csv" or sample.reason is not None:
        return {"checked": False, "columns": [], "reason": sample.reason}
    return {"checked": True, "columns": [field.name for field in sample.fields]}


# -----------------------------------------------------------------------------
# Execution and publication registration
# -----------------------------------------------------------------------------


def _evidence_table(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise invalid("Missing Engine registration evidence for custom publication.")
    return cast(dict[str, object], value)


def _nested(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise invalid(f"Engine evidence is missing {label}.")
    return cast(dict[str, object], value)


def check_evidence(evidence: object, prepared: dict[str, Any]) -> dict[str, Any]:
    """Bind Engine evidence to the pinned schema, profile and recording."""
    table = _evidence_table(evidence)
    profile: dict[str, Any] = prepared["profile"]
    recording: dict[str, Any] = prepared["recording"]
    stream: dict[str, Any] = prepared["stream"]
    schema_pin: dict[str, Any] = prepared["schema"]
    if (
        table.get("registration_version") != 1
        or table.get("schema_version") != 1
        or table.get("operation") != "normalize_custom"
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
    published_profile = _nested(table.get("normalization_profile"), "normalization_profile")
    if (
        published_profile.get("id") != profile["id"]
        or published_profile.get("fingerprint") != profile["fingerprint"]
    ):
        raise invalid("Custom publication profile identity differs from the pinned profile.")
    published_input = _nested(table.get("input"), "input")
    if (
        published_input.get("sha256") != recording["sha256"]
        or published_input.get("path") != recording["path"]
    ):
        raise invalid("Custom publication input differs from the registered recording.")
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
    return table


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
    registration = await register_publication(paths, evidence, prepared=prepared)
    receipt: dict[str, Any] = {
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
        "registration": registration,
        "operation_directory": str(operation),
        "publication": "committed",
    }
    (operation / "execution.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return receipt


async def recover_registration(
    paths: ProjectPaths,
    prepared: dict[str, Any],
    *,
    executable: Path | None = None,
    limit: float = 600,
) -> dict[str, Any]:
    """Register an already published destination from retained physical evidence."""
    root = Path(prepared["output"]["dataset_path"])
    if not (root / "manifest.json").is_file():
        raise invalid(f"No committed publication manifest is available at {root}.")
    binary = service.engine_binary(paths, executable)
    response = supervised(
        [str(binary), "--canonical-verify", str(root)], cwd=paths.root, timeout=limit
    )
    if response.returncode:
        raise invalid(f"Engine verification of {root} failed: {response.stdout[-512:]}")
    evidence = check_evidence(
        _read_engine_output(response.stdout, "custom canonical verification"), prepared
    )
    registration = await register_publication(paths, evidence, prepared=prepared)
    return {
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
        "registration": registration,
        "recovery": True,
    }


async def register_publication(
    paths: ProjectPaths, evidence: dict[str, Any], *, prepared: dict[str, Any]
) -> dict[str, Any]:
    """Persist Engine evidence in one registry transaction, idempotently."""
    recording = prepared["recording"]
    instrument = prepared["instrument"]
    stream = prepared["stream"]
    schema = prepared["schema"]
    profile = prepared["profile"]
    storage_root = await disk(lambda: str(Path(evidence["path"]).resolve()))
    manifest_sha256 = str(evidence["manifest_sha256"])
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
                    or int(existing[3]) != instrument["id"]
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
            conflict = await connection.execute(
                """SELECT id FROM canonical_datasets
                   WHERE instrument_id=? AND engine_dataset_id=?""",
                (instrument["id"], str(evidence["dataset_id"])),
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
                    integrity_status,engine_job_id,engine_dataset_id,evidence)
                   VALUES (?,?,?,?,?,'custom',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   RETURNING id""",
                (
                    schema["id"],
                    schema["version"],
                    schema["fingerprint"],
                    profile["id"],
                    profile["fingerprint"],
                    instrument["id"],
                    instrument["exchange_id"],
                    stream["stream_id"],
                    evidence.get("instrument_namespace"),
                    evidence["start_timestamp_ns"],
                    evidence["end_timestamp_ns"],
                    evidence["events_written"],
                    evidence["files_written"],
                    storage_root,
                    evidence["manifest_path"],
                    manifest_sha256,
                    evidence["integrity_status"],
                    evidence["job_id"],
                    str(evidence["dataset_id"]),
                    json_text(evidence),
                ),
            )
            row = await inserted.fetchone()
            assert row is not None
            dataset_id = int(row[0])
            files: dict[str, int] = {}
            for file in evidence["files"]:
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
            await connection.execute(
                """INSERT INTO canonical_dataset_inputs(dataset_id,recording_id,input_sha256)
                   VALUES (?,?,?)""",
                (dataset_id, recording["id"], recording["sha256"]),
            )
    return {"dataset_id": dataset_id, "files": files, "publication": "registered"}


async def _file_ids(connection: AsyncConnection[TupleRow], dataset_id: int) -> dict[str, int]:
    cursor = await connection.execute(
        "SELECT id,relative_path FROM canonical_dataset_files WHERE dataset_id=? ORDER BY relative_path",
        (dataset_id,),
    )
    return {str(path): int(file_id) for file_id, path in await cursor.fetchall()}


# -----------------------------------------------------------------------------
# Discovery of registered custom publications
# -----------------------------------------------------------------------------


async def find_publications(
    paths: ProjectPaths,
    *,
    schema_id: str | None = None,
    schema_version: int | None = None,
    instrument_id: int | None = None,
    profile_id: str | None = None,
    include_files: bool = True,
) -> list[dict[str, Any]]:
    """Browse registered custom canonical publications without reading Parquet."""
    query = """
        SELECT id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
               profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
               instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
               storage_root,manifest_path,manifest_sha256,integrity_status,status,created_at,
               schema_description
        FROM canonical_publications
        WHERE status='complete'
          AND (? IS NULL OR canonical_schema_id=?)
          AND (? IS NULL OR canonical_schema_version=?)
          AND (? IS NULL OR instrument_id=?)
          AND (? IS NULL OR profile_id=?)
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
                instrument_id,
                instrument_id,
                profile_id,
                profile_id,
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
                        "description": row[21],
                    },
                    "profile": {"id": str(row[4]), "fingerprint": str(row[5])},
                    "data_type": str(row[6]),
                    "instrument_id": int(row[7]),
                    "exchange_id": row[8],
                    "stream_id": str(row[9]),
                    "instrument_namespace": row[10],
                    "start_timestamp_ns": row[11],
                    "end_timestamp_ns": row[12],
                    "rows": int(row[13]),
                    "files_written": int(row[14]),
                    "storage_root": str(row[15]),
                    "manifest_path": str(row[16]),
                    "manifest_sha256": str(row[17]),
                    "integrity_status": str(row[18]),
                    "status": str(row[19]),
                    "created_at": row[20],
                    "files": files,
                }
            )
    return publications
