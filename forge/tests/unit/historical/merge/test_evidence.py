"""Registry binding consumes Engine metadata without touching market data."""

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from forge.historical.merge import evidence
from forge.shared import compatibility
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def selection() -> list[dict[str, Any]]:
    return [
        {
            "database_id": i,
            "namespace": "ns",
            "engine_id": 92,
            "path": "/source",
            "primary_file": f"depth/part-{i}.parquet",
            "file_sha256": str(i) * 64,
            "manifest_sha256": "a" * 64,
            "stream_id": "book",
            "stream_rank": 5,
            "content_type": "depth",
            "memberships": [
                {"stream_id": "book", "market_category": "linear", "exchange": "bybit"}
            ],
        }
        for i in [3, 4, 5]
    ]


def record(root: Path) -> dict[str, Any]:
    return {
        "registration_version": 1,
        "schema_version": 1,
        "operation": "merge",
        "verified": True,
        "instrument_namespace": compatibility.MERGE_IDENTITY,
        "path": str(root),
        "manifest_path": str(root / "manifest.json"),
        "manifest_sha256": "b" * 64,
        "processing_job_sha256": "c" * 64,
        "publication_checksums_sha256": "d" * 64,
        "engine_dataset_id": "48",
        "manifest": {"files_written": 1},
        "resolved_job": {"job_id": 48, "operation": "merge", "output": {"dataset_path": str(root)}},
        "input_manifest_sha256": ["a" * 64],
        "inventory_sha256": {"timeline/part.parquet": "f" * 64},
        "file_summaries": [
            {
                "path": "timeline/part.parquet",
                "summary_version": 1,
                "memberships": [
                    {
                        "stream_id": "book",
                        "stream_rank": 5,
                        "source_publication_id": "92",
                        "exchange": "bybit",
                        "start_timestamp_ns": 150,
                        "end_timestamp_ns": 220,
                    }
                ],
                "lineage": [
                    {
                        "stream_rank": 5,
                        "source_publication_id": "92",
                        "primary_file": "depth/part-3.parquet",
                        "reconstruction_only": True,
                    },
                    {
                        "stream_rank": 5,
                        "source_publication_id": "92",
                        "primary_file": "depth/part-4.parquet",
                        "reconstruction_only": False,
                    },
                ],
            }
        ],
    }


def test_maps_only_contributing_files_including_reconstruction(tmp_path: Path) -> None:
    supplied = record(tmp_path)
    verified = evidence.registration_evidence(supplied, tmp_path)
    retained = evidence.bind_job(verified, selection(), supplied["resolved_job"])
    summary = retained["file_summaries"][0]
    assert summary["contributing_dataset_ids"] == [3, 4]
    (member,) = summary["memberships"]
    assert member["input_file_dataset_id"] is None
    assert member["market_category"] == "linear"
    assert (member["start_timestamp_ns"], member["end_timestamp_ns"]) == (150, 220)
    assert [item["database_id"] for item in retained["merge_inputs"]] == [3, 4, 5]
    assert not list(tmp_path.iterdir())


def test_zero_level_update_has_only_index_provenance(tmp_path: Path) -> None:
    supplied = record(tmp_path)
    summary = supplied["file_summaries"][0]
    summary["lineage"] = [
        {
            "stream_rank": 5,
            "source_publication_id": "92",
            "primary_file": None,
            "event_index": "depth/events.parquet",
            "reconstruction_only": False,
        }
    ]
    evidence.bind_job(supplied, selection(), supplied["resolved_job"])
    assert summary["contributing_dataset_ids"] == []
    assert summary["memberships"][0]["input_file_dataset_id"] is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("registration_version", 2),
        ("schema_version", True),
        ("verified", False),
        ("path", "/other"),
        ("file_summaries", None),
        ("manifest_sha256", "bad"),
        ("instrument_namespace", "other"),
    ],
)
def test_envelope_rejects_missing_or_misdirected_evidence(
    tmp_path: Path, field: str, value: object
) -> None:
    with pytest.raises(FinThesisError):
        evidence.registration_evidence({**record(tmp_path), field: value}, tmp_path)


def test_refuses_stale_submission_and_foreign_contribution(tmp_path: Path) -> None:
    supplied = record(tmp_path)
    with pytest.raises(FinThesisError, match="expected job"):
        evidence.bind_job(supplied, selection(), {**supplied["resolved_job"], "job_id": 77})
    supplied["file_summaries"][0]["lineage"][0]["primary_file"] = "foreign"
    with pytest.raises(FinThesisError, match="unselected merge input"):
        evidence.bind_job(supplied, selection(), supplied["resolved_job"])


def test_current_engine_cannot_silently_downgrade_after_missing_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    help_result = Mock(returncode=0, stdout="Usage: finthesis-merge --registration-evidence")
    monkeypatch.setattr(evidence, "supervised", Mock(return_value=help_result))
    monkeypatch.setattr(evidence, "resolve", Mock(side_effect=AssertionError))
    with pytest.raises(FinThesisError, match="Missing merge registration evidence"):
        evidence.validate(paths, tmp_path, tmp_path / "engine", legacy_only=True)
