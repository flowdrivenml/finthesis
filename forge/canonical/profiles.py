"""Declarative custom normalization profiles.

A profile describes how one provider's records map into a registered canonical
schema version. Structural validation happens here; the Engine compiles the
profile into a plan and returns the authoritative profile fingerprint.
"""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path
from typing import Any, cast

from forge.canonical.engine import (
    engine_issue_messages,
    validate_job_document,
    validate_job_document_async,
)
from forge.canonical.service import (
    CONTAINERS,
    CONVERSIONS,
    MAPPING_KEYS,
    MAX_SCHEMA_BYTES,
    NORMALIZATION_KEYS,
    PROFILE_ID,
    PROFILE_KEYS,
    REFERENCE,
    SOURCE_KEYS,
    TIMESTAMP_ENCODINGS,
    find_installed,
    find_installed_async,
    invalid,
    profile_catalogue,
    profile_path,
    synthetic_job,
    write_exclusive,
)
from forge.historical.archives.storage.files import disk
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths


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


async def validate_custom_profile_async(
    paths: ProjectPaths,
    text: str,
    *,
    expected_id: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Compile a custom profile asynchronously through the Engine supervisor."""
    profile = parse_profile(text, expected_id=expected_id)
    schema = await find_installed_async(
        paths, profile["schema_id"], profile["schema_version"], executable=executable
    )
    if schema.fingerprint == "":
        raise invalid("Canonical schema fingerprint is unavailable.")
    job = synthetic_job(paths, profile, schema, executable=executable)
    result = await validate_job_document_async(paths, job, executable=executable)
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
            write_exclusive(destination, text.encode("utf-8"))
            created = True
            publication = "installed"
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    finally:
        lock.close()
    return {**validation, "publication": publication}


async def register_custom_profile_async(
    paths: ProjectPaths, text: str, *, executable: Path | None = None
) -> dict[str, Any]:
    """Validate and install one profile without blocking the event loop."""
    validation = await validate_custom_profile_async(paths, text, executable=executable)
    destination = profile_path(paths, validation["id"])
    lock = await disk(acquire_file_lock, paths.root / ".finthesis-schemas.lock")
    created = False
    try:
        if destination.exists():
            existing = await disk(read_profile_file, destination)
            current = await validate_custom_profile_async(
                paths, existing, expected_id=validation["id"], executable=executable
            )
            if current["fingerprint"] != validation["fingerprint"]:
                raise invalid(
                    f"Different interpretation already installed for profile '{validation['id']}'. "
                    "Install a new profile ID or remove the existing profile first."
                )
            publication = "reused"
            validation = current
        else:
            await disk(write_exclusive, destination, text.encode("utf-8"))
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
