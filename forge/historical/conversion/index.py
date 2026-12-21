"""Associate Engine-owned output evidence with one submitted conversion job."""

from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from forge.historical.conversion.contract import Digest, Job
from forge.historical.engine.process import joined_io, supervise
from forge.shared.errors import FinThesisError


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    manifest: str
    manifest_document: dict[str, Any]
    fingerprints: dict[str, Digest]
    events: int
    statistics: dict[str, Any]
    output: dict[str, Any]
    size_bytes: int
    events_read: int
    materialized_partitions: int | None = None


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["convert"]
    schema_version: int
    registration_version: int
    verified: bool
    job_id: int
    job: Job
    publication: Publication


def read_evidence(
    path: Path, job: Job, pinned: dict[str, Any], legacy: bool = False
) -> dict[str, Any]:
    """Accept an exact Engine response. No output file is opened here."""
    if path.resolve() != path or not path.is_file():
        raise FinThesisError(
            "Missing or unsafe Engine conversion evidence. Recover indexing before reuse."
        )
    try:
        evidence = Evidence.model_validate_json(path.read_bytes())
    except ValidationError as error:
        raise FinThesisError("Invalid or unsupported Engine conversion evidence.") from error
    publication = evidence.publication
    root = Path(job.output.dataset_path)
    required = {"manifest.json", "execution.json", "conversion-runtime.json"}
    if not legacy:
        required.add("publication-checksums.json")
    if (
        not evidence.verified
        or (evidence.schema_version, evidence.registration_version) != (1, 1)
        or evidence.job != job
        or evidence.job_id != job.job_id
        or root.resolve() != root
        or Path(publication.manifest) != root / "manifest.json"
        or publication.manifest_document.get("job_id") != job.job_id
        or pinned["root"] != job.input_merge
        or int(pinned["engine_publication_id"]) != job.source.merge_job_id
        or not required.issubset(publication.fingerprints)
        or any(
            Path(name).is_absolute() or ".." in Path(name).parts or str(Path(name)) != name
            for name in publication.fingerprints
        )
    ):
        raise FinThesisError(
            "Engine evidence disagrees with the submitted conversion or source binding."
        )
    return publication.model_dump(exclude_none=True)


async def verify_retained(
    binary: Path, submission: Path, job: Job, pinned: dict[str, Any], *, legacy: bool
) -> dict[str, Any]:
    """A retained job requires fresh physical verification in the managed Engine."""
    mode = "--verify-legacy-conversion" if legacy else "--verify-conversion"
    with TemporaryDirectory(prefix="finthesis-convert-verify-") as directory:
        root = await joined_io(Path(directory).resolve)
        target = root / "evidence.json"
        code, interrupted = await supervise(
            [str(binary), mode, str(submission), str(target)],
            root,
            root,
            preflight=True,
        )
        if interrupted:
            raise asyncio.CancelledError
        if code:
            reason = await joined_io((root / "engine-stderr.log").read_text)
            raise FinThesisError(f"Conversion verification failed. {reason[-2000:]}")
        return await joined_io(read_evidence, target, job, pinned, legacy)
