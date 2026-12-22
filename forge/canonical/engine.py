"""Rust Engine invocation for canonical schema validation and planning.

Forge never reimplements schema or plan semantics: the managed Engine binary
validates schema documents, fingerprints them and compiles normalization
plans. This module owns the process boundary and its versioned JSON responses.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, cast

from forge.canonical.models import SchemaValidation
from forge.historical.engine.managed import resolve, supervised
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

MAX_SCHEMA_BYTES = 256 * 1024
ENGINE_BINARY_ENV = "FINTHESIS_ENGINE_BINARY"

_VALIDATION_CACHE: dict[str, dict[str, Any]] = {}


def invalid(message: str) -> FinThesisError:
    return FinThesisError(message)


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


def read_schema_file(path: Path) -> str:
    """Read one bounded canonical schema document from the filesystem."""
    if path.is_symlink() or not path.is_file():
        raise invalid(f"Canonical schema must be a regular file: {path}")
    if path.stat().st_size > MAX_SCHEMA_BYTES:
        raise invalid(f"Canonical schema exceeds {MAX_SCHEMA_BYTES} bytes: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeError as error:
        raise invalid(f"Canonical schema is not valid UTF-8: {path}") from error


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
