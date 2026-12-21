"""Consume Rust normalization evidence without interpreting physical artifacts."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any, cast

from forge.historical.engine.managed import resolve
from forge.historical.engine.process import ProcessControl
from forge.shared import compatibility
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

REGISTRATION_VERSION = 1


def registration_evidence(value: object, root: Path, *, raw: bool) -> dict[str, Any]:
    """Accept the supported result envelope and bind it to the requested destination."""
    if not isinstance(value, dict):
        raise FinThesisError("Missing normalization registration evidence from the Engine.")
    evidence = cast(dict[str, Any], value)
    if (
        any(
            type(evidence.get(key)) is not int or evidence[key] != REGISTRATION_VERSION
            for key in ("registration_version", "schema_version")
        )
        or evidence.get("operation") != "normalize"
        or evidence.get("verified") is not True
    ):
        raise FinThesisError("Unsupported or unverified normalization registration evidence.")
    if (
        evidence.get("path") != str(root)
        or evidence.get("manifest_path") != str(root / "manifest.json")
        or not isinstance(evidence.get("instrument_namespace"), str)
        or not evidence["instrument_namespace"]
        or not isinstance(evidence.get("engine_dataset_id"), str)
        or not isinstance(evidence.get("file_summaries"), list)
        or not evidence["file_summaries"]
        or not isinstance(evidence.get("manifest"), dict)
        or type(evidence["manifest"].get("files_written")) is not int
        or not isinstance(evidence.get("resolved_job"), dict)
        or not isinstance(evidence.get("inventory_sha256"), dict)
        or not evidence["inventory_sha256"]
        or not isinstance(evidence.get("effective_runtime"), dict)
        or (raw and not isinstance(evidence.get("raw_size"), dict))
        or (raw and not isinstance(evidence.get("raw_sha256"), dict))
        or any(
            not isinstance(evidence.get(key), str)
            or not re.fullmatch("[0-9a-f]{64}", evidence[key])
            for key in (
                "manifest_sha256",
                "processing_job_sha256",
                "processing_runtime_sha256",
                "publication_checksums_sha256",
            )
        )
    ):
        raise FinThesisError("Incomplete or misdirected normalization registration evidence.")
    return evidence


def bind_job(
    paths: ProjectPaths,
    document: dict[str, Any],
    job: dict[str, Any],
    submitted_sha256: str,
    evidence: dict[str, Any],
    expected_raw: dict[str, str] | None,
) -> dict[str, Any]:
    """Associate an Engine response with the pinned submission, never with a new recipe."""
    resolved = evidence["resolved_job"]
    if (
        evidence["engine_dataset_id"] != str(job["dataset_id"])
        or evidence.get("job_id") != job["job_id"]
        or evidence["manifest"].get("job_id") != job["job_id"]
        or evidence["manifest"].get("dataset_id") != job["dataset_id"]
        or evidence["manifest"].get("content_type") != job["output"]["content_type"]
        or evidence.get("submitted_sha256") != submitted_sha256
        or resolved["job_id"] != job["job_id"]
        or resolved["dataset_id"] != job["dataset_id"]
        or evidence["content_type"] != job["output"]["content_type"]
        or evidence["instrument_namespace"] != document["instrument_namespace"]
        or not resolved["tasks"]
        or any(
            task.get("raw_schema", {}).get(compatibility.SUBMISSION) != submitted_sha256
            for task in resolved["tasks"]
        )
        or Path(resolved["output"]["staging_path"]) != paths.root / job["output"]["staging_path"]
        or {Path(task["input_path"]) for task in resolved["tasks"]}
        != {paths.root / task["input_path"] for task in job["tasks"]}
    ):
        raise FinThesisError(
            f"Committed dataset identity differs from submitted job {job['job_id']}."
        )
    if expected_raw is not None:
        if evidence["raw_sha256"] != expected_raw:
            raise FinThesisError("Raw archives changed since the request was submitted.")
        evidence["expected_raw_sha256"] = expected_raw
    return evidence


def verify(
    paths: ProjectPaths,
    source: Path,
    *,
    binary: Path | None = None,
    selected_files: set[str] | None = None,
    raw: bool = False,
    control: ProcessControl | None = None,
) -> dict[str, Any]:
    """Request current physical evidence from Rust for reuse, inspection or recovery."""
    root = source.parent if source.name == "manifest.json" else source
    if root.is_symlink() or source.is_symlink():
        raise FinThesisError("Dataset root must not be a symlink.")
    root = root.resolve()
    command = [
        str(binary or resolve(paths)),
        "--validate-dataset",
        str(root),
        "--registration-evidence",
    ]
    if raw:
        command.extend(["--raw-root", str(paths.raw_dir)])
    if selected_files is not None:
        if not selected_files:
            raise FinThesisError("Choose at least one normalized primary file.")
        for name in sorted(selected_files):
            command.extend(["--primary-file", name])
    # The ordinary preflight captures only a bounded diagnostic tail. A publication
    # can have many files, so retain the complete response, one publication at a time.
    owner = control or ProcessControl()
    with (
        TemporaryFile() as diagnostics,
        subprocess.Popen(
            command,
            cwd=paths.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=diagnostics,
            start_new_session=True,
        ) as process,
        owner.track(process),
    ):
        data, _ = process.communicate()
        if process.returncode:
            diagnostics.seek(max(0, diagnostics.tell() - 4096))
            reason = (diagnostics.read(4096) or data[-4096:]).decode(errors="replace").strip()
            raise FinThesisError(f"Rust committed-output validation failed: {reason}")
    try:
        return registration_evidence(json.loads(data), root, raw=raw)
    except ValueError as error:
        raise FinThesisError(
            "Rust returned invalid normalization registration evidence."
        ) from error
