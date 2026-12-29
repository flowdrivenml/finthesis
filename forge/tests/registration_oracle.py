"""Independent reference calculations for tiny, deliberately synthetic test fixtures."""

import importlib
from collections import defaultdict
from pathlib import Path
from typing import Any

from forge.datasets.legacy_summaries import legacy_file_summaries


def merged_file_memberships(
    root: Path,
    manifest: dict[str, Any],
    inputs: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Compute expected provenance and bounds for the isolated fixture."""

    pa: Any = importlib.import_module("pyarrow")
    pq: Any = importlib.import_module("pyarrow.parquet")
    source_members = {
        (item["engine_id"], member["stream_id"]): member
        for item in inputs
        for member in item["memberships"]
    }
    selected_files: dict[tuple[int, str | None], set[int]] = defaultdict(set)
    for item in inputs:
        selected_files[item["engine_id"], item.get("stream_id")].add(item["database_id"])
    streams = {(s["dataset_id"], s["stream_rank"]): s for s in manifest["streams"]}
    causal = manifest.get("timeline_ordering") == "causal"
    keys = ["dataset_id", "stream_rank"]
    if causal:
        keys.append("reconstruction_only")
    results: dict[str, list[dict[str, Any]]] = {}
    for file in manifest["files"]:
        observed: dict[tuple[int, int], tuple[int, int]] = {}
        for batch in pq.ParquetFile(root / file["path"]).iter_batches(
            columns=[*keys, "event_timestamp_ns"]
        ):
            grouped = (
                pa.Table.from_batches([batch])
                .group_by(keys, use_threads=False)
                .aggregate([("event_timestamp_ns", "min"), ("event_timestamp_ns", "max")])
            )
            groups: list[dict[str, int]] = grouped.to_pylist()
            for group in groups:
                if group.get("reconstruction_only"):
                    continue
                key = (group["dataset_id"], group["stream_rank"])
                lo, hi = group["event_timestamp_ns_min"], group["event_timestamp_ns_max"]
                start, end = observed.get(key, (lo, hi))
                observed[key] = (min(start, lo), max(end, hi))
        memberships: list[dict[str, Any]] = []
        for (publication, rank), (start, end) in sorted(
            observed.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            s = streams[publication, rank]
            identity = source_members.get((publication, s["stream_id"]), {})
            candidates = selected_files.get(
                (publication, s["stream_id"]), selected_files[publication, None]
            )
            contributor = next(iter(candidates)) if len(candidates) == 1 else None
            memberships.append(
                {
                    "stream_id": s["stream_id"],
                    "stream_rank": rank,
                    "source_publication_id": str(publication),
                    "kind": s.get("kind"),
                    "input_file_dataset_id": contributor,
                    "exchange": identity.get("exchange", s["exchange"]),
                    "symbol": s["symbol"],
                    "instrument_id": s["instrument_id"],
                    "instrument_type": identity.get("instrument_type"),
                    "market_category": identity.get("market_category"),
                    "start_timestamp_ns": start,
                    "end_timestamp_ns": end,
                }
            )
        results[file["path"]] = memberships
    return results


def registration_fixture(evidence: dict[str, Any]) -> dict[str, Any]:
    """Supply the Engine envelope for tests using manufactured metadata."""
    return {
        **evidence,
        "registration_version": 1,
        "schema_version": 1,
        "verified": True,
        "file_summaries": legacy_file_summaries(evidence),
    }
