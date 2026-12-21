"""Consume Engine merge evidence and associate exact parents with registry IDs."""

from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

from forge.historical.engine.managed import resolve, supervised
from forge.historical.engine.process import ProcessControl
from forge.shared import compatibility
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def _supported_file(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    item = cast(dict[str, Any], value)
    return (
        type(item.get("summary_version")) is int
        and item["summary_version"] == 1
        and isinstance(item.get("lineage"), list)
        and isinstance(item.get("memberships"), list)
    )


def registration_evidence(value: object, root: Path) -> dict[str, Any]:
    """Accept only supported, verified responses addressed to this publication."""
    if not isinstance(value, dict):
        raise FinThesisError("Missing merge registration evidence from the Engine.")
    evidence = cast(dict[str, Any], value)
    if (
        any(
            type(evidence.get(key)) is not int or evidence[key] != 1
            for key in ("registration_version", "schema_version")
        )
        or evidence.get("operation") != "merge"
        or evidence.get("verified") is not True
    ):
        raise FinThesisError("Unsupported or unverified merge registration evidence.")
    if (
        evidence.get("path") != str(root)
        or evidence.get("manifest_path") != str(root / "manifest.json")
        or evidence.get("instrument_namespace") != compatibility.MERGE_IDENTITY
        or not isinstance(evidence.get("resolved_job"), dict)
        or not isinstance(evidence.get("manifest"), dict)
        or not isinstance(evidence.get("inventory_sha256"), dict)
        or not isinstance(evidence.get("file_summaries"), list)
        or not evidence["file_summaries"]
        or not all(_supported_file(item) for item in evidence["file_summaries"])
        or any(
            not re.fullmatch("[0-9a-f]{64}", str(evidence.get(key)))
            for key in ("manifest_sha256", "processing_job_sha256", "publication_checksums_sha256")
        )
    ):
        raise FinThesisError("Incomplete or misdirected merge registration evidence.")
    return evidence


def validate(
    paths: ProjectPaths,
    source: Path,
    binary: Path,
    *,
    legacy_only: bool = False,
    control: ProcessControl | None = None,
) -> dict[str, Any]:
    """Revalidate committed artifacts in Rust for recovery or pre-v1 pinned jobs."""
    root = source.parent if source.name == "manifest.json" else source
    if root.is_symlink() or source.is_symlink():
        raise FinThesisError("Merge dataset must not be a symlink.")
    root = root.resolve()
    # Old retained pipelines can still execute a pinned pre-v1 merger. Only
    # substitute the validator, never the executable for the submitted job.
    help_result = supervised([str(binary), "--help"], cwd=paths.root)
    if help_result.returncode or not any(
        f"Usage: {name} " in help_result.stdout
        for name in ("finthesis-merge", *compatibility.RETAINED_ENGINES)
        if name.endswith("-merge")
    ):
        raise FinThesisError("Could not establish the pinned merge Engine protocol.")
    if "--registration-evidence" not in help_result.stdout:
        binary = resolve(paths, "merge")
    elif legacy_only:
        raise FinThesisError("Missing merge registration evidence from the Engine.")
    command = [str(binary), "--validate-dataset", str(root), "--registration-evidence"]
    owner = control or ProcessControl()
    with (
        subprocess.Popen(
            command,
            cwd=paths.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        ) as process,
        owner.track(process),
    ):
        data, diagnostics = process.communicate()
    if process.returncode:
        reason = (diagnostics or data)[-4096:].decode(errors="replace").strip()
        raise FinThesisError(f"Rust merged-output validation failed: {reason}")
    try:
        return registration_evidence(json.loads(data), root)
    except ValueError as error:
        raise FinThesisError("Rust returned invalid merge registration evidence.") from error


def bind_job(
    evidence: dict[str, Any], selected: list[dict[str, Any]], expected: dict[str, Any]
) -> dict[str, Any]:
    """Map Engine primary file references through the exact reviewed selection."""
    publications: dict[str, str] = {}
    parents: dict[tuple[str, str], dict[str, Any]] = {}
    streams: dict[tuple[str, str], set[int]] = defaultdict(set)
    identities: dict[tuple[str, str], dict[str, Any]] = {}
    for item in selected:
        publication = str(item["engine_id"])
        publications.setdefault(publication, item["manifest_sha256"])
        key = (publication, item["primary_file"])
        if key in parents or publications[publication] != item["manifest_sha256"]:
            raise FinThesisError("Ambiguous selected merge publication or file.")
        parents[key] = item
        for member in item["memberships"]:
            stream = (publication, member["stream_id"])
            streams[stream].add(item["database_id"])
            identities[stream] = member
    if (
        evidence["resolved_job"] != expected
        or expected["operation"] != "merge"
        or expected["output"]["dataset_path"] != evidence["path"]
        or evidence.get("engine_dataset_id") != str(expected["job_id"])
        or evidence.get("input_manifest_sha256") != list(publications.values())
    ):
        raise FinThesisError("Committed merge output disagrees with expected job or inputs.")
    memberships: dict[str, list[dict[str, Any]]] = {}
    for summary in evidence["file_summaries"]:
        contributors: set[int] = set()
        observed: set[tuple[str, int, str]] = set()
        if not summary["lineage"]:
            raise FinThesisError("Missing merge file lineage.")
        for link in summary["lineage"]:
            publication = link["source_publication_id"]
            rank = link["stream_rank"]
            primary = link["primary_file"]
            if primary is None:
                # A zero-level update is retained by its auxiliary event index
                # alone. Never invent a contributing canonical price level.
                candidates = [
                    item
                    for (engine, name), item in parents.items()
                    if engine == publication
                    and item.get("content_type") == "depth"
                    and str(Path(name).with_name("events.parquet")) == link.get("event_index")
                ]
                parent = next(iter(candidates), None)
            else:
                parent = parents.get((publication, primary))
            if parent is None or parent.get("stream_rank", rank) != rank:
                raise FinThesisError("Engine file lineage refers to an unselected merge input.")
            if primary is not None:
                contributors.add(parent["database_id"])
            if not link["reconstruction_only"]:
                for source in parent["memberships"]:
                    observed.add((publication, rank, source["stream_id"]))
        summary["contributing_dataset_ids"] = sorted(contributors)
        for member in summary["memberships"]:
            stream = (member["source_publication_id"], member["stream_id"])
            identity = identities.get(stream)
            if identity is None or (stream[0], member["stream_rank"], stream[1]) not in observed:
                raise FinThesisError("Engine membership refers to an unselected merge stream.")
            # Keep the legacy singular field only for unambiguous streams.
            # All exact physical parents are persisted independently above.
            candidates = streams[stream]
            member.update(
                exchange=identity.get("exchange", member["exchange"]),
                market_category=identity.get("market_category"),
                instrument_type=identity.get("instrument_type"),
                input_file_dataset_id=next(iter(candidates))
                if len(candidates) == 1 and not candidates.isdisjoint(contributors)
                else None,
            )
        memberships[summary["path"]] = summary["memberships"]
    keys = (
        "database_id",
        "namespace",
        "engine_id",
        "path",
        "primary_file",
        "file_sha256",
        "manifest_sha256",
    )
    keys += tuple(
        key
        for key in ("stream_id", "stream_rank", "content_type")
        if all(key in item for item in selected)
    )
    evidence["file_memberships"] = memberships
    evidence["merge_inputs"] = [{key: item[key] for key in keys} for item in selected]
    return evidence
