"""Declarative canonical schema catalogue, Engine validation and source profiles.

Rust remains authoritative for physical schema interpretation: schema documents
are validated and fingerprinted by the Engine, and normalization profiles are
compiled into an execution plan by the Engine before any record is read. Forge
owns configuration, catalogue files, registry persistence and discovery.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any, cast

from forge.canonical.models import (
    BuiltinSchema,
    InstalledSchema,
    SchemaSummary,
    SchemaValidation,
)
from forge.historical.engine.managed import resolve, supervised
from forge.shared.errors import FinThesisError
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

_VALIDATION_CACHE: dict[str, dict[str, Any]] = {}


def invalid(message: str) -> FinThesisError:
    return FinThesisError(message)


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


def read_schema_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise invalid(f"Canonical schema must be a regular file: {path}")
    if path.stat().st_size > MAX_SCHEMA_BYTES:
        raise invalid(f"Canonical schema exceeds {MAX_SCHEMA_BYTES} bytes: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise invalid(f"Canonical schema is not valid UTF-8: {path}") from error


# -----------------------------------------------------------------------------
# Engine invocation
# -----------------------------------------------------------------------------


ENGINE_BINARY_ENV = "FINTHESIS_ENGINE_BINARY"


def engine_binary(paths: ProjectPaths, executable: Path | None = None) -> Path:
    """Resolve the managed Engine binary, allowing an explicit experimental override."""
    configured = os.environ.get(ENGINE_BINARY_ENV)
    if executable is not None:
        binary = executable
    elif configured:
        binary = Path(configured).expanduser()
    else:
        binary = resolve(paths)
    if not binary.is_file():
        raise invalid(
            f"Engine binary is unavailable: {binary}. Build it with ft engine build normalize "
            f"or point {ENGINE_BINARY_ENV} at a compiled finthesis-normalize."
        )
    return binary


def run_engine(
    paths: ProjectPaths,
    arguments: list[str],
    *,
    executable: Path | None = None,
    timeout: float = 120,
) -> tuple[int, str]:
    binary = engine_binary(paths, executable)
    response = supervised([str(binary), *arguments], cwd=paths.root, timeout=timeout)
    return response.returncode, response.stdout


def parse_engine_json(output: str, subject: str) -> dict[str, Any]:
    text = output.strip()
    if not text:
        raise invalid(f"Engine returned no output for {subject}.")
    try:
        value = json.loads(text)
    except ValueError:
        lines = [line for line in text.splitlines() if line.lstrip().startswith("{")]
        for line in reversed(lines):
            try:
                value = json.loads(line)
                break
            except ValueError:
                continue
        else:
            raise invalid(f"Engine returned invalid JSON for {subject}: {text[:512]}") from None
    if not isinstance(value, dict):
        raise invalid(f"Engine returned an unexpected {subject} response.")
    return cast(dict[str, Any], value)


def validate_schema_text(
    paths: ProjectPaths, text: str, *, executable: Path | None = None
) -> SchemaValidation:
    """Validate and fingerprint one schema document through the Rust Engine."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cached = _VALIDATION_CACHE.get(digest)
    if cached is None:
        with tempfile.TemporaryDirectory(prefix="finthesis-schema-") as temporary:
            candidate = Path(temporary) / "schema.toml"
            candidate.write_text(text, encoding="utf-8")
            _, output = run_engine(
                paths, ["--canonical-schema-validate", str(candidate)], executable=executable
            )
        payload = parse_engine_json(output, "canonical schema validation")
        _VALIDATION_CACHE[digest] = payload
        cached = payload
    return SchemaValidation.model_validate(cached)


def validate_schema_file(
    paths: ProjectPaths, path: Path, *, executable: Path | None = None
) -> SchemaValidation:
    return validate_schema_text(paths, read_schema_file(path), executable=executable)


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


def _write_exclusive(destination: Path, data: bytes) -> None:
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

    validation = validate_schema_text(paths, text, executable=executable)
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
            current = validate_schema_file(paths, destination, executable=executable)
            if not current.valid or current.schema_summary is None:
                raise invalid(f"Installed schema {destination} is invalid; repair it first.")
            if current.schema_summary.fingerprint != fingerprint:
                raise invalid(
                    f"Schema {schema_id}@{version} is already installed with fingerprint "
                    f"{current.schema_summary.fingerprint}. Incompatible changes require a new version."
                )
        else:
            _write_exclusive(destination, text.encode("utf-8"))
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
# Custom normalization profiles
# -----------------------------------------------------------------------------


def _table(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise invalid(f"{label} must be a table.")
    return cast(dict[str, object], value)


def _text(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise invalid(f"{label} must be a string.")
    return value


def parse_profile(text: str, *, expected_id: str | None = None) -> dict[str, Any]:
    """Structurally validate one custom normalization profile document."""
    try:
        loaded = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise invalid(f"Invalid canonical profile TOML: {error}") from error
    document = cast(dict[str, object], loaded)
    return validate_profile_document(document, expected_id=expected_id)


def validate_profile_document(
    document: dict[str, object], *, expected_id: str | None = None
) -> dict[str, Any]:
    unknown = set(document) - PROFILE_KEYS
    if unknown:
        raise invalid(f"Unknown canonical profile keys: {', '.join(sorted(unknown))}")
    if document.get("schema_version") != 2 or document.get("kind") != "canonical_profile":
        raise invalid('Expected schema_version = 2 and kind = "canonical_profile".')
    profile_id = _text(document.get("id"), "profile id")
    match = PROFILE_ID.fullmatch(profile_id)
    if match is None:
        raise invalid(
            "Profile ID must be exchange.instrument_type.market_category.<canonical_schema>."
        )
    if expected_id is not None and profile_id != expected_id:
        raise invalid("Requested profile ID differs from the submitted definition.")
    exchange, instrument, market, schema_id = match.groups()
    for field_name, token in (
        ("exchange", exchange),
        ("instrument_type", instrument),
        ("market_category", market),
    ):
        if document.get(field_name) != token:
            raise invalid(f"Profile {field_name} contradicts its namespaced ID.")
    format_code = _text(document.get("format_code"), "format_code")
    if not format_code.strip():
        raise invalid("Profile requires a non-empty format_code.")
    description = document.get("description")
    if description is not None and not isinstance(description, str):
        raise invalid("Profile description must be a string.")
    source = _table(document.get("source"), "[source]")
    extra = set(source) - SOURCE_KEYS
    if extra:
        raise invalid(f"Unknown profile source keys: {', '.join(sorted(extra))}")
    layout_value = source.get("format")
    if not isinstance(layout_value, str) or layout_value not in {"csv", "jsonl"}:
        raise invalid('source.format must be "csv" or "jsonl".')
    layout: str = layout_value
    container = source.get("container", "plain")
    if not isinstance(container, str) or container not in CONTAINERS:
        raise invalid(f"source.container must be one of {', '.join(sorted(CONTAINERS))}.")
    ordering = source.get("ordering", "chronological")
    if ordering not in {"chronological", "timestamp_sortable"}:
        raise invalid('source.ordering must be "chronological" or "timestamp_sortable".')
    header = source.get("header")
    delimiter = source.get("delimiter")
    if layout == "csv":
        if not isinstance(header, bool):
            raise invalid("CSV sources require source.header = true or false.")
        if delimiter is not None and (
            not isinstance(delimiter, str) or len(delimiter) != 1 or not delimiter.isascii()
        ):
            raise invalid("source.delimiter must be a single ASCII character.")
    elif "header" in source or "delimiter" in source:
        raise invalid("JSONL sources do not accept source.header or source.delimiter.")
    normalization = _table(document.get("normalization"), "[normalization]")
    extra = set(normalization) - NORMALIZATION_KEYS
    if extra:
        raise invalid(f"Unknown profile normalization keys: {', '.join(sorted(extra))}")
    if normalization.get("target") != "custom":
        raise invalid('Custom canonical profiles require normalization.target = "custom".')
    reference = _text(normalization.get("canonical_schema"), "normalization.canonical_schema")
    parsed = REFERENCE.fullmatch(reference)
    if parsed is None:
        raise invalid("normalization.canonical_schema must be '<id>@<version>'.")
    canonical_id, canonical_version = parsed.group(1), parsed.group(2)
    if canonical_version is None:
        raise invalid("normalization.canonical_schema must pin an explicit schema version.")
    if canonical_id != schema_id:
        raise invalid(
            f"Profile ID ends with '{schema_id}' but targets canonical schema '{canonical_id}'."
        )
    encoding = normalization.get("timestamp_encoding")
    if not isinstance(encoding, str) or encoding not in TIMESTAMP_ENCODINGS:
        raise invalid(
            "normalization.timestamp_encoding must be one of "
            f"{', '.join(sorted(TIMESTAMP_ENCODINGS))}."
        )
    raw_nulls = normalization.get("null_values", [])
    if not isinstance(raw_nulls, list) or any(
        not isinstance(item, str) for item in cast(list[object], raw_nulls)
    ):
        raise invalid("normalization.null_values must be a list of strings.")
    null_values = [str(item) for item in cast(list[object], raw_nulls)]
    trim = normalization.get("trim", False)
    if not isinstance(trim, bool):
        raise invalid("normalization.trim must be a boolean.")
    mapping = _table(normalization.get("mapping"), "normalization.mapping")
    if not mapping:
        raise invalid("Profile requires a non-empty [normalization.mapping] table.")
    compiled_mapping: dict[str, dict[str, object]] = {}
    for target, entry in mapping.items():
        compiled_mapping[target] = _compile_mapping_entry(target, entry, layout)
    return {
        "id": profile_id,
        "schema_id": canonical_id,
        "schema_version": int(canonical_version),
        "format_code": format_code,
        "exchange": exchange,
        "instrument_type": instrument,
        "market_category": market,
        "description": description,
        "source": {
            "format": layout,
            "container": container,
            "header": header,
            "delimiter": delimiter,
            "ordering": ordering,
        },
        "timestamp_encoding": encoding,
        "null_values": null_values,
        "trim": trim,
        "mapping": compiled_mapping,
        "definition": document,
    }


def _compile_mapping_entry(target: str, entry: object, layout: str) -> dict[str, object]:
    if isinstance(entry, str):
        if not entry.strip():
            raise invalid(f"normalization.mapping.{target}: source field must not be empty.")
        return {"source": entry}
    if not isinstance(entry, dict):
        raise invalid(
            f"normalization.mapping.{target}: use a source field name or a mapping table."
        )
    table = cast(dict[str, object], entry)
    unknown = set(table) - MAPPING_KEYS
    if unknown:
        raise invalid(
            f"normalization.mapping.{target}: unknown mapping keys {', '.join(sorted(unknown))}."
        )
    if layout == "jsonl" and "position" in table:
        raise invalid(f"normalization.mapping.{target}: JSONL sources do not use positions.")
    choices = sum(key in table for key in ("source", "position", "constant"))
    if choices != 1:
        raise invalid(
            f"normalization.mapping.{target}: declare exactly one of source, position or constant."
        )
    if "source" in table:
        source = table["source"]
        if not isinstance(source, str) or not source.strip():
            raise invalid(f"normalization.mapping.{target}: source must be a non-empty string.")
    if "position" in table:
        position = table["position"]
        if type(position) is not int or not 0 <= position < 1_000_000:
            raise invalid(
                f"normalization.mapping.{target}: position must be a non-negative integer."
            )
    if "encoding" in table and table["encoding"] not in TIMESTAMP_ENCODINGS:
        raise invalid(
            f"normalization.mapping.{target}: encoding must be one of "
            f"{', '.join(sorted(TIMESTAMP_ENCODINGS))}."
        )
    if "multiplier" in table:
        multiplier = table["multiplier"]
        if not isinstance(multiplier, str) or not multiplier.strip():
            raise invalid(f"normalization.mapping.{target}: multiplier must be a decimal string.")
    if "conversion" in table and table["conversion"] not in CONVERSIONS:
        raise invalid(f'normalization.mapping.{target}: conversion must be "abs" or "map".')
    if "values" in table:
        if table.get("conversion") != "map":
            raise invalid(f'normalization.mapping.{target}: values require conversion = "map".')
        values = _table(table["values"], f"normalization.mapping.{target}.values")
        if not values or any(not isinstance(value, str) for value in values.values()):
            raise invalid(
                f"normalization.mapping.{target}: values must map strings to canonical strings."
            )
    if table.get("conversion") == "map" and "values" not in table:
        raise invalid(f"normalization.mapping.{target}: map conversion requires values.")
    if "null_values" in table:
        tokens = table["null_values"]
        if not isinstance(tokens, list) or any(
            not isinstance(token, str) for token in cast(list[object], tokens)
        ):
            raise invalid(f"normalization.mapping.{target}: null_values must be a list of strings.")
    if "constant" in table and (
        table["constant"] is None or isinstance(table["constant"], (list, dict))
    ):
        raise invalid(
            f"normalization.mapping.{target}: constant must be a string, number or boolean."
        )
    return dict(table)


def profile_job_parts(profile: dict[str, Any]) -> dict[str, Any]:
    """Translate a validated custom profile into the Engine job configuration."""
    return {
        "source": {
            "format": profile["source"]["format"],
            "container": profile["source"]["container"],
            "member": None,
            "header": profile["source"]["header"],
            "delimiter": profile["source"]["delimiter"],
            "ordering": (
                "source_ordered"
                if profile["source"]["ordering"] == "chronological"
                else "timestamp_sortable"
            ),
        },
        "timestamp_encoding": profile["timestamp_encoding"],
        "null_values": profile["null_values"],
        "trim": profile["trim"],
        "mapping": profile["mapping"],
    }


def installed_profiles(paths: ProjectPaths) -> list[dict[str, Any]]:
    root = profile_catalogue(paths)
    if not root.exists():
        return []
    if root.is_symlink():
        raise invalid(f"Custom profile catalogue must not be a symlink: {root}")
    entries: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.toml")):
        if PROFILE_ID.fullmatch(path.stem) is None:
            continue
        text = path.read_text(encoding="utf-8")
        parsed = parse_profile(text, expected_id=path.stem)
        entries.append(
            {
                "id": parsed["id"],
                "schema_id": parsed["schema_id"],
                "schema_version": parsed["schema_version"],
                "exchange": parsed["exchange"],
                "instrument_type": parsed["instrument_type"],
                "market_category": parsed["market_category"],
                "format_code": parsed["format_code"],
                "description": parsed["description"],
                "location": str(path),
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "definition": parsed["definition"],
            }
        )
    return entries


def find_profile(paths: ProjectPaths, profile_id: str) -> dict[str, Any]:
    path = profile_path(paths, profile_id)
    if not path.is_file():
        available = ", ".join(item["id"] for item in installed_profiles(paths)) or "none"
        raise invalid(
            f"Custom normalization profile '{profile_id}' is not installed. Available: {available}"
        )
    text = path.read_text(encoding="utf-8")
    parsed = parse_profile(text, expected_id=profile_id)
    return {
        "id": parsed["id"],
        "location": str(path),
        "path": parsed,
        "definition": parsed["definition"],
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def new_profile_template(
    *, schema_id: str, exchange: str, instrument_type: str, market_category: str, version: int = 1
) -> str:
    profile_id = f"{exchange}.{instrument_type}.{market_category}.{schema_id}"
    if PROFILE_ID.fullmatch(profile_id) is None:
        raise invalid(
            "Profile identity must be exchange.instrument_type.market_category.<canonical_schema>."
        )
    return f'''# Custom canonical normalization profile for schema {schema_id}@{version}.
# Verify every source field, encoding and mapping against your recordings.
schema_version = 2
kind = "canonical_profile"
id = "{profile_id}"
format_code = "{exchange}-{schema_id}-v1"
exchange = "{exchange}"
instrument_type = "{instrument_type}"
market_category = "{market_category}"

[source]
container = "plain"     # plain | gzip | zip | tar_gzip
format = "csv"          # csv | jsonl
header = true           # CSV only
ordering = "chronological"  # chronological | timestamp_sortable

[normalization]
target = "custom"
canonical_schema = "{schema_id}@{version}"
timestamp_encoding = "milliseconds"   # seconds|milliseconds|microseconds|nanoseconds|iso8601_nanoseconds
null_values = ["", "NULL"]
trim = true

[normalization.mapping]
# event_timestamp_ns = "fundingTime"
# Every non-nullable canonical field must be mapped explicitly, for example:
# value = "value"
#
# Table form supports explicit conversions:
# [normalization.mapping.quantity]
# source = "qty"
# multiplier = "10"
'''


def validate_custom_profile(
    paths: ProjectPaths,
    text: str,
    *,
    expected_id: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile a custom profile against its installed canonical schema."""
    profile = parse_profile(text, expected_id=expected_id)
    schema = find_installed(
        paths, profile["schema_id"], profile["schema_version"], executable=executable
    )
    if schema.fingerprint == "":
        raise invalid("Canonical schema fingerprint is unavailable.")
    job = synthetic_job(paths, profile, schema, executable=executable)
    result = validate_job_document(paths, job, executable=executable)
    if not result.get("valid"):
        details = "; ".join(engine_issue_messages(result))
        raise invalid(f"Custom profile '{profile['id']}' is invalid: {details}")
    plan = result["plan"]
    return {
        "id": profile["id"],
        "schema_id": profile["schema_id"],
        "schema_version": profile["schema_version"],
        "schema_fingerprint": schema.fingerprint,
        "fingerprint": plan.get("profile_fingerprint"),
        "location": str(profile_path(paths, profile["id"])),
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "definition": profile["definition"],
        "plan": plan,
        "validation": "Rust normalization plan compilation",
    }


def engine_issue_messages(result: dict[str, Any]) -> list[str]:
    """Render Engine validation issues as actionable diagnostics."""
    issues = result.get("issues")
    messages: list[str] = []
    if isinstance(issues, list):
        for issue in cast(list[object], issues):
            if isinstance(issue, dict):
                table = cast(dict[str, object], issue)
                message = str(table.get("message", "invalid definition"))
                code = table.get("code")
                messages.append(f"{message} ({code})" if code else message)
            else:
                messages.append(str(issue))
    return messages


def validate_job_document(
    paths: ProjectPaths, job: dict[str, Any], *, executable: Path | None = None
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="finthesis-plan-") as temporary:
        candidate = Path(temporary) / "job.json"
        candidate.write_text(json.dumps(job), encoding="utf-8")
        _, output = run_engine(
            paths, ["--canonical-plan-validate", str(candidate)], executable=executable
        )
    return parse_engine_json(output, "canonical plan validation")


def register_custom_profile(
    paths: ProjectPaths, text: str, *, executable: Path | None = None
) -> dict[str, Any]:
    """Validate and install one custom normalization profile, idempotently."""
    validation = validate_custom_profile(paths, text, executable=executable)
    destination = profile_path(paths, validation["id"])
    lock = acquire_file_lock(paths.root / ".finthesis-schemas.lock")
    created = False
    try:
        if destination.exists():
            current = validate_custom_profile(
                paths,
                read_profile_file(destination),
                expected_id=validation["id"],
                executable=executable,
            )
            if current["fingerprint"] != validation["fingerprint"]:
                raise invalid(
                    f"Different interpretation already installed for profile '{validation['id']}'. "
                    "Install a new profile ID or remove the existing profile first."
                )
            publication = "reused"
            validation = current
        else:
            _write_exclusive(destination, text.encode("utf-8"))
            created = True
            publication = "installed"
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    finally:
        lock.close()
    return {**validation, "publication": publication}


def read_profile_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SCHEMA_BYTES:
        raise invalid(f"Custom profile must be a regular bounded TOML file: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise invalid(f"Custom profile is not valid UTF-8: {path}") from error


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
    "find_profile",
    "installed_profiles",
    "installed_schemas",
    "new_profile_template",
    "new_template",
    "parse_profile",
    "profile_catalogue",
    "profile_job_parts",
    "profile_path",
    "register_custom_profile",
    "register_schema",
    "validate_custom_profile",
    "validate_job_document",
    "validate_schema_file",
    "validate_schema_text",
]
