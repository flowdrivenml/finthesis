"""Declarative canonical schema catalogue, Engine validation and source profiles.

Rust remains authoritative for physical schema interpretation: schema documents
are validated and fingerprinted by the Engine, and normalization profiles are
compiled into an execution plan by the Engine before any record is read. Forge
owns configuration, catalogue files, registry persistence and discovery.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any, cast

from forge.canonical.engine import (
    ENGINE_BINARY_ENV,
    engine_binary,
    engine_issue_messages,
    invalid,
    parse_engine_json,
    read_schema_file,
    run_engine,
    run_engine_async,
    validate_job_document,
    validate_job_document_async,
    validate_schema_file,
    validate_schema_file_async,
    validate_schema_text,
    validate_schema_text_async,
)
from forge.canonical.models import (
    BuiltinSchema,
    InstalledSchema,
    SchemaSummary,
    SchemaValidation,
)
from forge.historical.archives.storage.files import disk
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths

MAX_SCHEMA_BYTES = 256 * 1024
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
PROFILE_ID = re.compile(
    r"^([a-z][a-z0-9_]*)\.(spot|perpetual|future|option|equity)\."
    r"(spot|linear|inverse|option|equity)\.([a-z][a-z0-9_]{0,63})$"
)
REFERENCE = re.compile(r"^([a-z][a-z0-9_]{0,63})(?:@([1-9][0-9]{0,8}))?$")
TIMESTAMP_ENCODINGS = frozenset(
    {
        "seconds",
        "milliseconds",
        "microseconds",
        "nanoseconds",
        "iso8601_nanoseconds",
    }
)
CONTAINERS = frozenset({"plain", "gzip", "zip", "tar_gzip"})
CONVERSIONS = frozenset({"abs", "map"})
MAPPING_KEYS = frozenset(
    {
        "source",
        "position",
        "constant",
        "encoding",
        "multiplier",
        "conversion",
        "values",
        "null_values",
    }
)
SOURCE_KEYS = frozenset({"container", "format", "header", "delimiter", "ordering"})
NORMALIZATION_KEYS = frozenset(
    {
        "target",
        "canonical_schema",
        "timestamp_encoding",
        "null_values",
        "trim",
        "mapping",
    }
)
PROFILE_KEYS = frozenset(
    {
        "schema_version",
        "kind",
        "id",
        "format_code",
        "exchange",
        "instrument_type",
        "market_category",
        "description",
        "source",
        "normalization",
    }
)
ENVELOPE_FIELD_NAMES = (
    "event_timestamp_ns",
    "system_timestamp_ns",
    "exchange",
    "instrument_id",
    "symbol",
    "stream_id",
)
DEFAULT_PARQUET = {"row_group_target_bytes": 67_108_864, "file_target_bytes": 268_435_456}
DEFAULT_INTEGRITY_RULES = (
    "parse_failure",
    "invalid_record",
    "sequence_gap",
    "timestamp_regression",
    "missing_snapshot",
    "invalid_book",
    "transformation_failure",
)

# -----------------------------------------------------------------------------
# Catalogue locations
# -----------------------------------------------------------------------------


def catalogue(paths: ProjectPaths) -> Path:
    return paths.engine_config_dir / "normalize/schemas"


def profile_catalogue(paths: ProjectPaths) -> Path:
    return paths.engine_config_dir / "normalize/profiles/custom"


def require_safe_path(paths: ProjectPaths, path: Path) -> Path:
    try:
        relative = path.relative_to(paths.root)
    except ValueError:
        raise invalid(f"Path must be inside the workspace: {path}") from None
    current = paths.root
    for part in relative.parts:
        current /= part
        if part == ".." or current.is_symlink():
            raise invalid(f"Unsafe catalogue path: {current}")
    return path


def schema_path(paths: ProjectPaths, schema_id: str, version: int) -> Path:
    if not IDENTIFIER.fullmatch(schema_id) or version < 1:
        raise invalid(f"Invalid canonical schema identity: {schema_id}@{version}")
    return require_safe_path(paths, catalogue(paths) / schema_id / f"{version}.toml")


def profile_path(paths: ProjectPaths, profile_id: str) -> Path:
    identity = PROFILE_ID.fullmatch(profile_id)
    if identity is None:
        raise invalid(
            "Profile ID must be exchange.instrument_type.market_category.<canonical_schema>."
        )
    return require_safe_path(paths, profile_catalogue(paths) / f"{profile_id}.toml")


# -----------------------------------------------------------------------------
# Built-in schemas
# -----------------------------------------------------------------------------


def _column(
    name: str, data_type: str, nullable: bool, *, envelope: bool = False
) -> dict[str, object]:
    return {"name": name, "type": data_type, "nullable": nullable, "envelope": envelope}


def _field(name: str, data_type: str, nullable: bool, **extra: object) -> dict[str, object]:
    return {"name": name, "type": data_type, "nullable": nullable, **extra}


_ENVELOPE_COLUMNS: tuple[dict[str, object], ...] = (
    _column("event_timestamp_ns", "Int64", False, envelope=True),
    _column("system_timestamp_ns", "Int64", True, envelope=True),
    _column("exchange", "Utf8", False, envelope=True),
    _column("instrument_id", "Int64", False, envelope=True),
    _column("symbol", "Utf8", False, envelope=True),
    _column("stream_id", "Utf8", False, envelope=True),
)
_DECIMAL_COLUMN = "Decimal256(76, 28)"

BUILTIN_SCHEMAS: tuple[BuiltinSchema, ...] = (
    BuiltinSchema(
        id="trade",
        version=1,
        description="Built-in canonical trade event (Rust CanonicalEvent::Trade).",
        fields=(
            _field("trade_id", "string", True, unit="native_id"),
            _field("sequence", "uint64", True, unit="sequence"),
            _field("side", "enum", False, values=["buy", "sell", "unknown"]),
            _field("price", "decimal256(76,28)", False, unit="quote_price"),
            _field("quantity_base", "decimal256(76,28)", True, unit="base"),
            _field("quantity_quote", "decimal256(76,28)", True, unit="quote"),
            _field("quantity_contracts", "decimal256(76,28)", True, unit="contracts"),
            _field("is_rpi", "bool", True),
            _field("trade_iv", "decimal256(76,28)", True),
            _field("mark_iv", "decimal256(76,28)", True),
            _field("index_price", "decimal256(76,28)", True),
            _field("mark_price", "decimal256(76,28)", True),
        ),
        columns=_ENVELOPE_COLUMNS
        + (
            _column("trade_id", "Utf8", True),
            _column("sequence", "UInt64", True),
            _column("side", "Utf8", False),
            _column("price", _DECIMAL_COLUMN, False),
            _column("quantity_base", _DECIMAL_COLUMN, True),
            _column("quantity_quote", _DECIMAL_COLUMN, True),
            _column("quantity_contracts", _DECIMAL_COLUMN, True),
            _column("is_rpi", "Boolean", True),
            _column("trade_iv", _DECIMAL_COLUMN, True),
            _column("mark_iv", _DECIMAL_COLUMN, True),
            _column("index_price", _DECIMAL_COLUMN, True),
            _column("mark_price", _DECIMAL_COLUMN, True),
        ),
    ),
    BuiltinSchema(
        id="l2_level_update",
        version=1,
        description="Built-in canonical absolute L2 level update (Rust CanonicalEvent::L2LevelUpdate).",
        fields=(
            _field("side", "enum", False, values=["bid", "ask"]),
            _field("price", "decimal256(76,28)", False, unit="quote_price"),
            _field("quantity_base", "decimal256(76,28)", True, unit="base"),
            _field("quantity_quote", "decimal256(76,28)", True, unit="quote"),
            _field("quantity_contracts", "decimal256(76,28)", True, unit="contracts"),
            _field("order_count", "uint64", True),
        ),
        columns=_ENVELOPE_COLUMNS
        + (
            _column("side", "Utf8", False),
            _column("price", _DECIMAL_COLUMN, False),
            _column("quantity_base", _DECIMAL_COLUMN, True),
            _column("quantity_quote", _DECIMAL_COLUMN, True),
            _column("quantity_contracts", _DECIMAL_COLUMN, True),
            _column("order_count", "UInt64", True),
        ),
    ),
)


def builtin_schemas() -> list[BuiltinSchema]:
    return list(BUILTIN_SCHEMAS)


def builtin_schema(schema_id: str) -> BuiltinSchema | None:
    return next((item for item in BUILTIN_SCHEMAS if item.id == schema_id), None)


# -----------------------------------------------------------------------------
# Installed schemas
# -----------------------------------------------------------------------------


def installed_schemas(
    paths: ProjectPaths, *, executable: Path | None = None
) -> list[InstalledSchema]:
    root = catalogue(paths)
    if not root.exists():
        return []
    if root.is_symlink():
        raise invalid(f"Canonical schema catalogue must not be a symlink: {root}")
    entries: list[InstalledSchema] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.is_symlink():
            continue
        if IDENTIFIER.fullmatch(directory.name) is None:
            continue
        for path in sorted(directory.glob("*.toml")):
            if re.fullmatch(r"[1-9][0-9]*", path.stem) is None:
                continue
            text = read_schema_file(path)
            validation = validate_schema_text(paths, text, executable=executable)
            if not validation.valid or validation.schema_summary is None:
                details = "; ".join(issue.render() for issue in validation.issues)
                raise invalid(f"Installed schema {path} fails validation: {details}")
            summary = validation.schema_summary
            if summary.id != directory.name or str(summary.version) != path.stem:
                raise invalid(
                    f"Installed schema location disagrees with its identity: {path} declares {summary.reference}"
                )
            entries.append(
                InstalledSchema(
                    id=summary.id,
                    version=summary.version,
                    fingerprint=summary.fingerprint,
                    description=summary.description,
                    location=str(path),
                    definition_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    summary=summary,
                    document=validation.document or {},
                    definition=text,
                )
            )
    entries.sort(key=lambda item: (item.id, item.version))
    return entries


async def installed_schemas_async(
    paths: ProjectPaths, *, executable: Path | None = None
) -> list[InstalledSchema]:
    root = catalogue(paths)
    if not root.exists():
        return []
    if root.is_symlink():
        raise invalid(f"Canonical schema catalogue must not be a symlink: {root}")
    entries: list[InstalledSchema] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.is_symlink():
            continue
        if IDENTIFIER.fullmatch(directory.name) is None:
            continue
        for path in sorted(directory.glob("*.toml")):
            if re.fullmatch(r"[1-9][0-9]*", path.stem) is None:
                continue
            text = await disk(read_schema_file, path)
            validation = await validate_schema_text_async(paths, text, executable=executable)
            if not validation.valid or validation.schema_summary is None:
                details = "; ".join(issue.render() for issue in validation.issues)
                raise invalid(f"Installed schema {path} fails validation: {details}")
            summary = validation.schema_summary
            if summary.id != directory.name or str(summary.version) != path.stem:
                raise invalid(
                    f"Installed schema location disagrees with its identity: {path} declares {summary.reference}"
                )
            entries.append(
                InstalledSchema(
                    id=summary.id,
                    version=summary.version,
                    fingerprint=summary.fingerprint,
                    description=summary.description,
                    location=str(path),
                    definition_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    summary=summary,
                    document=validation.document or {},
                    definition=text,
                )
            )
    entries.sort(key=lambda item: (item.id, item.version))
    return entries


async def find_installed_async(
    paths: ProjectPaths,
    schema_id: str,
    version: int | None = None,
    *,
    executable: Path | None = None,
) -> InstalledSchema:
    installed = await installed_schemas_async(paths, executable=executable)
    candidates = [item for item in installed if item.id == schema_id]
    if not candidates:
        available = sorted({item.id for item in installed})
        raise invalid(
            f"Canonical schema '{schema_id}' is not installed. "
            f"Available: {', '.join(available) or 'none'}"
        )
    if version is None:
        return max(candidates, key=lambda item: item.version)
    for item in candidates:
        if item.version == version:
            return item
    raise invalid(
        f"Canonical schema '{schema_id}' has no version {version}; installed versions: "
        f"{', '.join(str(item.version) for item in candidates)}"
    )


def find_installed(
    paths: ProjectPaths,
    schema_id: str,
    version: int | None = None,
    *,
    executable: Path | None = None,
) -> InstalledSchema:
    candidates = [
        item for item in installed_schemas(paths, executable=executable) if item.id == schema_id
    ]
    if not candidates:
        available = sorted({item.id for item in installed_schemas(paths, executable=executable)})
        raise invalid(
            f"Canonical schema '{schema_id}' is not installed. "
            f"Available: {', '.join(available) or 'none'}"
        )
    if version is None:
        return max(candidates, key=lambda item: item.version)
    for item in candidates:
        if item.version == version:
            return item
    raise invalid(
        f"Canonical schema '{schema_id}' has no version {version}; installed versions: "
        f"{', '.join(str(item.version) for item in candidates)}"
    )


def split_reference(reference: str) -> tuple[str, int | None]:
    match = REFERENCE.fullmatch(reference)
    if match is None:
        raise invalid(
            f"Invalid canonical schema reference {reference!r}; use '<id>' or '<id>@<version>'."
        )
    return match.group(1), int(match.group(2)) if match.group(2) else None


# -----------------------------------------------------------------------------
# Authoring, registration, export
# -----------------------------------------------------------------------------


def new_template(schema_id: str, version: int = 1) -> str:
    if not IDENTIFIER.fullmatch(schema_id):
        raise invalid(f"Schema identifier must match [a-z][a-z0-9_]*: {schema_id!r}")
    if version < 1:
        raise invalid("Schema version must be at least 1")
    return f'''schema_version = 1

[schema]
id = "{schema_id}"
version = {version}
description = "Describe what the canonical observation represents"

# The common FinThesis event envelope is added automatically:
# event_timestamp_ns, system_timestamp_ns, exchange, instrument_id, symbol, stream_id.
# Declare only the additional payload fields below.

[[fields]]
name = "value"
type = "decimal"
precision = 38
scale = 18
nullable = false
unit = "ratio"
'''


def duplicate_schema(text: str, new_id: str, new_version: int) -> str:
    if not IDENTIFIER.fullmatch(new_id):
        raise invalid(f"Schema identifier must match [a-z][a-z0-9_]*: {new_id!r}")
    if new_version < 1:
        raise invalid("Schema version must be at least 1")
    updated = re.sub(r'(?m)^(\s*id\s*=\s*)"[^"]*"', rf'\g<1>"{new_id}"', text, count=1)
    updated = re.sub(r"(?m)^(\s*version\s*=\s*)[0-9]+", rf"\g<1>{new_version}", updated, count=1)
    if updated == text:
        raise invalid("Schema document does not declare [schema] id and version.")
    return updated


def write_exclusive(destination: Path, data: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.parent.is_symlink() or destination.parent.parent.is_symlink():
        raise invalid("Unsafe catalogue symlink.")
    descriptor, filename = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.link(filename, destination)
    finally:
        Path(filename).unlink(missing_ok=True)


async def register_schema(
    paths: ProjectPaths, text: str, *, executable: Path | None = None
) -> dict[str, Any]:
    """Validate and install one canonical schema version, idempotently."""
    from forge.shared.database.connection import database_connection, database_dsn

    validation = await validate_schema_text_async(paths, text, executable=executable)
    if not validation.valid or validation.schema_summary is None or validation.document is None:
        details = "; ".join(issue.render() for issue in validation.issues)
        raise invalid(f"Canonical schema is invalid: {details}")
    summary: SchemaSummary = validation.schema_summary
    schema_id, version, fingerprint = summary.id, summary.version, summary.fingerprint
    if builtin_schema(schema_id) is not None:
        raise invalid(f"Schema id '{schema_id}' is reserved for a built-in canonical schema.")
    destination = schema_path(paths, schema_id, version)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lock = acquire_file_lock(paths.root / ".finthesis-schemas.lock")
    created = False
    try:
        if destination.exists():
            current = await validate_schema_file_async(paths, destination, executable=executable)
            if not current.valid or current.schema_summary is None:
                raise invalid(f"Installed schema {destination} is invalid; repair it first.")
            if current.schema_summary.fingerprint != fingerprint:
                raise invalid(
                    f"Schema {schema_id}@{version} is already installed with fingerprint "
                    f"{current.schema_summary.fingerprint}. Incompatible changes require a new version."
                )
        else:
            write_exclusive(destination, text.encode("utf-8"))
            created = True
        async with database_connection(database_dsn(paths.root)) as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    "SELECT fingerprint FROM canonical_schemas WHERE id=? AND version=?",
                    (schema_id, version),
                )
                row = await cursor.fetchone()
                if row is not None and row[0] != fingerprint:
                    raise invalid(
                        f"Registered schema {schema_id}@{version} has fingerprint {row[0]}. "
                        "Register incompatible changes as a new version."
                    )
                if row is None:
                    await connection.execute(
                        """INSERT INTO canonical_schemas
                           (id,version,fingerprint,document_version,description,definition,definition_sha256)
                           VALUES (?,?,?,?,?,?,?)""",
                        (
                            schema_id,
                            version,
                            fingerprint,
                            1,
                            summary.description,
                            text,
                            digest,
                        ),
                    )
        publication = "installed" if created else "reused"
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    finally:
        lock.close()
    return {
        "id": schema_id,
        "version": version,
        "reference": f"{schema_id}@{version}",
        "fingerprint": fingerprint,
        "description": summary.description,
        "location": str(destination),
        "definition_sha256": digest,
        "document": validation.document,
        "schema": summary.model_dump(),
        "publication": publication,
        "validation": "Rust canonical schema validation and fingerprinting",
    }


def export_schema(paths: ProjectPaths, reference: str) -> str:
    schema_id, version = split_reference(reference)
    if builtin_schema(schema_id) is not None and version in (None, 1):
        raise invalid(
            f"Built-in schema '{schema_id}' is defined by the Engine and cannot be exported as a user schema."
        )
    return find_installed(paths, schema_id, version).definition


# -----------------------------------------------------------------------------
# Job documents
# -----------------------------------------------------------------------------


def runtime_defaults(paths: ProjectPaths) -> tuple[dict[str, Any], dict[str, Any]]:
    """Effective runtime resources and integrity policy for custom jobs."""
    resources: dict[str, Any] = {
        "workers": 1,
        "memory_budget_bytes": 1 << 30,
        "scratch_path": str(paths.data_root / ".work/canonical"),
        "scratch_budget_bytes": 1 << 30,
        "parquet": dict(DEFAULT_PARQUET),
    }
    policy: dict[str, Any] = {"enabled": True}
    for category in DEFAULT_INTEGRITY_RULES:
        policy[category] = {
            "action": "fail",
            "max_count": 0,
            "max_rate": None,
            "minimum_samples": 0,
            "windows": {},
        }
    config = paths.runtime_config("normalize")
    if config.is_file():
        try:
            document = tomllib.loads(config.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as error:
            raise invalid(
                f"Cannot read normalization runtime configuration {config}: {error}"
            ) from error
        if isinstance(document.get("resources"), dict):
            resources = cast(dict[str, Any], document["resources"])
        if isinstance(document.get("integrity_policy"), dict):
            policy = cast(dict[str, Any], document["integrity_policy"])
    return resources, policy


def build_job_document(
    *,
    paths: ProjectPaths,
    profile: dict[str, Any],
    schema: InstalledSchema,
    profile_fingerprint: str,
    job_id: int,
    dataset_id: int,
    instrument_namespace: str,
    stream: dict[str, Any],
    source: dict[str, Any],
    output: dict[str, str],
    resources: dict[str, Any] | None = None,
    integrity_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parts = profile_job_parts(profile)
    default_resources, default_policy = runtime_defaults(paths)
    source_document = {**parts["source"], **source}
    return {
        "protocol_version": 1,
        "kind": "canonical_custom_job",
        "job_id": job_id,
        "dataset_id": dataset_id,
        "instrument_namespace": instrument_namespace,
        "canonical_schema": {
            "id": schema.id,
            "version": schema.version,
            "fingerprint": schema.fingerprint,
            "document": schema.document,
        },
        "profile": {"id": profile["id"], "fingerprint": profile_fingerprint},
        "stream": stream,
        "source": source_document,
        "timestamp_encoding": parts["timestamp_encoding"],
        "null_values": parts["null_values"],
        "trim": parts["trim"],
        "mapping": parts["mapping"],
        "output": output,
        "resources": resources if resources is not None else default_resources,
        "integrity_policy": integrity_policy if integrity_policy is not None else default_policy,
    }


def synthetic_job(
    paths: ProjectPaths,
    profile: dict[str, Any],
    schema: InstalledSchema,
    *,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile configuration without a recording to obtain the profile fingerprint."""
    placeholder = paths.runs_dir / "canonical-profile-validation" / "placeholder"
    return build_job_document(
        paths=paths,
        profile=profile,
        schema=schema,
        profile_fingerprint="",
        job_id=1,
        dataset_id=1,
        instrument_namespace="local",
        stream={
            "exchange": profile["exchange"],
            "instrument_id": 1,
            "symbol": "PLACEHOLDER",
            "stream_id": f"{profile['exchange']}.{profile['instrument_type']}."
            f"{profile['market_category']}.PLACEHOLDER.{profile['schema_id']}",
        },
        source={
            "path": str(placeholder),
            "member": None,
        },
        output={
            "staging_path": str(placeholder.with_name("staging")),
            "dataset_path": str(placeholder.with_name("dataset")),
        },
    )


__all__ = [
    "BUILTIN_SCHEMAS",
    "ENVELOPE_FIELD_NAMES",
    "BuiltinSchema",
    "InstalledSchema",
    "SchemaSummary",
    "SchemaValidation",
    "build_job_document",
    "builtin_schema",
    "builtin_schemas",
    "catalogue",
    "duplicate_schema",
    "export_schema",
    "find_installed",
    "find_installed_async",
    "find_profile",
    "installed_profiles",
    "installed_schemas",
    "installed_schemas_async",
    "new_profile_template",
    "new_template",
    "parse_profile",
    "profile_catalogue",
    "profile_job_parts",
    "profile_path",
    "register_custom_profile",
    "register_custom_profile_async",
    "register_schema",
    "validate_custom_profile",
    "validate_custom_profile_async",
    "validate_job_document",
    "validate_job_document_async",
    "validate_schema_file",
    "validate_schema_text",
    "ENGINE_BINARY_ENV",
    "engine_binary",
    "engine_issue_messages",
    "parse_engine_json",
    "read_schema_file",
    "run_engine",
    "run_engine_async",
]


# Profile authoring and validation lives in `profiles`; re-exported here for
# existing callers.
from forge.canonical.profiles import (  # noqa: E402
    find_profile,
    installed_profiles,
    new_profile_template,
    parse_profile,
    profile_job_parts,
    register_custom_profile,
    register_custom_profile_async,
    validate_custom_profile,
    validate_custom_profile_async,
)
