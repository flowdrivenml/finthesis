"""Read pre-registration-v1 metadata for catalogue inspection and source selection."""

from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from forge.shared import compatibility
from forge.shared.errors import FinThesisError


def file_task_ids(manifest: dict[str, Any], *, normalize: bool) -> Iterator[tuple[str, set[int]]]:
    """Resolve primary file ownership using the registered manifest row spans."""
    streams = {s["directory"]: s for s in manifest.get("streams", []) if "directory" in s}
    offsets: dict[str, int] = defaultdict(int)
    for entry in sorted(manifest["files"], key=lambda item: item["path"]):
        name = entry["path"]
        directory = str(Path(name).parent)
        stream = streams.get(directory)
        start = offsets[directory]
        end = start + entry["rows"]
        offsets[directory] = end
        ids: set[int] = set()
        if stream:
            for source in stream["sources"]:
                ranges = source.get("ranges") or [source]
                if any(r["start_row"] < end and r["end_row"] > start for r in ranges):
                    ids.add(source["task_id"])
        elif normalize and Path(name).parts[0] == "tasks":
            ids.add(int(Path(name).parts[1]))
        yield name, ids


def legacy_file_summaries(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    manifest = evidence["manifest"]
    normalize = evidence["operation"] == "normalize"
    tasks = {task["task_id"]: task for task in evidence["resolved_job"].get("tasks", [])}
    streams = {
        stream["directory"]: stream
        for stream in manifest.get("streams", [])
        if "directory" in stream
    }
    entries = {entry["path"]: entry for entry in manifest["files"]}
    summaries: list[dict[str, Any]] = []
    for name, ids in file_task_ids(manifest, normalize=normalize):
        entry = entries[name]
        stream = streams.get(str(Path(name).parent))
        memberships: dict[tuple[Any, ...], dict[str, Any]] = {}
        for task_id in sorted(ids):
            task = tasks.get(task_id)
            if task is None:
                raise FinThesisError(f"Unknown source task {task_id} in {name}.")
            instrument: dict[str, Any] = (
                task.get("raw_schema", {}).get(compatibility.SOURCE, {}).get("instrument") or {}
            )
            membership = {
                "stream_id": stream["stream_id"] if stream else task["stream_id"],
                "exchange": task["exchange"],
                "instrument_id": task["instrument_id"],
                "symbol": task["symbol"],
                "instrument_type": instrument.get("instrument_type"),
                "market_category": instrument.get("market_category"),
                "start_timestamp_ns": entry["start_timestamp_ns"],
                "end_timestamp_ns": entry["end_timestamp_ns"],
            }
            memberships[tuple(membership.values())] = membership
        file_members = evidence.get("file_memberships", {}).get(name, list(memberships.values()))
        kinds = {member.get("kind") for member in file_members}
        content = (
            {"trade": "trades", "depth": "depth"}.get(next(iter(kinds)))
            if len(kinds) == 1
            else None
        )
        summaries.append(
            {
                **entry,
                "summary_version": 1,
                "content_type": content
                or evidence.get("content_type", manifest.get("content_type")),
                "memberships": file_members,
                "membership_scope": "file" if file_members else "unresolved",
                "integrity": manifest.get("integrity_status", "physical_validation"),
                "integrity_scope": "publication",
                "contributing_dataset_ids": sorted(
                    {
                        member["input_file_dataset_id"]
                        for member in file_members
                        if member.get("input_file_dataset_id") is not None
                    }
                ),
                "source_paths": sorted({tasks[tid]["input_path"] for tid in ids}),
            }
        )
    return summaries
