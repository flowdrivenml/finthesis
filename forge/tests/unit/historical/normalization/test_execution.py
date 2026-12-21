"""Orchestration policy without starting a processing subprocess."""

import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from forge.historical.normalization import execution
from forge.historical.normalization.evidence import registration_evidence
from forge.shared import compatibility
from forge.shared.config.library import ConfigurationNameError, run_reference
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


@pytest.mark.parametrize(
    "statuses,allow,interrupted,invalid,registration,expected,count",
    [
        (("complete", "complete"), False, False, "", "registered", "complete", 2),
        (("complete", "failed"), False, False, "", "registered", "failed", 0),
        (("complete", "failed"), True, False, "", "registered", "partial", 1),
        (("failed", "failed"), True, False, "", "registered", "failed", 0),
        (("complete", "failed"), True, False, "raw", "registered", "failed", 0),
        (("complete",), False, False, "submission", "registered", "failed", 0),
        (("complete",), False, False, "missing", "registered", "failed", 0),
        (("complete",), False, False, "job", "registered", "failed", 0),
        (("complete",), False, False, "runtime", "registered", "failed", 0),
        (("complete", "failed"), True, False, "", "pending", "failed", 0),
        (("complete", "complete"), True, True, "", "registered", "interrupted", 0),
    ],
)
def test_finish_requires_valid_verified_registrations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    statuses: tuple[str, ...],
    allow: bool,
    interrupted: bool,
    invalid: str,
    registration: str,
    expected: str,
    count: int,
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    document: dict[str, Any] = {
        "run_id": "submitted",
        "instrument_namespace": "fixture",
        "jobs": [],
    }
    raw = str(paths.raw_dir / "archive.gz")
    records: list[dict[str, Any]] = []
    for job_id, status in enumerate(statuses, 10):
        output = tmp_path / str(job_id)
        document["jobs"].append(
            {
                "job_id": job_id,
                "dataset_id": job_id + 2,
                "output": {
                    "dataset_path": str(output),
                    "staging_path": str(output) + ".staging",
                    "content_type": "trades",
                },
                "tasks": [{"input_path": raw}],
            }
        )
        records.append(
            {
                "job_id": job_id,
                "dataset_id": job_id + 2,
                "status": status,
                "manifest_path": str(output / "manifest.json"),
                "failure": {"code": "processing_failure", "message": "isolated failure"}
                if status == "failed"
                else None,
                "files_written": 1,
                "events_written": 4,
                "start_timestamp_ns": 1727683200000000001,
                "end_timestamp_ns": 1727683200000000002,
            }
        )
        if status == "complete":
            submitted = document["jobs"][-1]
            record = records[-1]
            record["registration_evidence"] = {
                "registration_version": 1,
                "schema_version": 1,
                "verified": True,
                "operation": "normalize",
                "job_id": -1 if invalid == "job" else submitted["job_id"],
                "submitted_sha256": "altered" if invalid == "submission" else "fixture",
                "manifest": {**record, "integrity_status": "clean", "content_type": "trades"},
                "resolved_job": {
                    **submitted,
                    "tasks": [
                        {"input_path": raw, "raw_schema": {compatibility.SUBMISSION: "fixture"}}
                    ],
                },
                "content_type": "trades",
                "instrument_namespace": "fixture",
                "engine_dataset_id": str(submitted["dataset_id"]),
                "path": str(output),
                "manifest_path": record["manifest_path"],
                "manifest_sha256": "a" * 64,
                "processing_job_sha256": "b" * 64,
                "processing_runtime_sha256": "c" * 64,
                "publication_checksums_sha256": "1" * 64,
                "effective_runtime": {"changed": True} if invalid == "runtime" else {},
                "raw_size": {raw: 123},
                "bytes_written": 42,
                "file_summaries": [{"path": "part.parquet"}],
                "inventory_sha256": {"part.parquet": "d" * 64},
                "raw_sha256": {raw: ("e" if invalid == "raw" else "f") * 64},
            }
            if invalid == "missing":
                del record["registration_evidence"]
    complete = all(status == "complete" for status in statuses)
    result_path = tmp_path / "engine.json"
    result_path.write_text(
        json.dumps(
            {
                "kind": "normalization_result",
                "schema_version": 1,
                "run_id": "submitted",
                "status": "complete" if complete else "failed",
                "error": None,
                "jobs": records,
            }
        )
    )
    receipt: dict[str, Any] = {
        "normalization": "interrupted" if interrupted else "complete" if complete else "failed",
        "exit_code": 0 if complete else 1,
        "engine_result_path": str(result_path),
        "effective_runtime": {},
        "allow_partial": allow,
        "execution_id": "fixture",
        "environment": "production",
        "registry_id": "registry-fixture",
        "submitted_sha256": "fixture",
        "source_sha256_by_job": {"10": {raw: "f" * 64}, "11": {raw: "f" * 64}},
    }
    registered: list[str] = []

    async def register(_paths: Any, items: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        registered.extend(item["path"] for item in items)
        mapping = {f"{path}/part.parquet": i for i, path in enumerate(registered, 1)}
        states = dict.fromkeys(mapping, "new")
        return {
            "publications": {
                path: {"files": {f"{path}/part.parquet": mapping[f"{path}/part.parquet"]}}
                for path in registered
            },
            "counts": {
                "publications": len(registered),
                "primary_files": len(mapping),
                "new": len(mapping),
                "reused": 0,
            },
            "file_states": states,
            "registration": registration,
            "catalogue_dataset_ids": mapping,
            "registration_receipt": str(tmp_path / "registration.json"),
            "error": "fixture outage",
        }

    monkeypatch.setattr(execution, "verify", Mock(side_effect=AssertionError("No second verifier")))
    monkeypatch.setattr(
        execution, "committed_job", Mock(side_effect=AssertionError("No second verification"))
    )
    monkeypatch.setattr(execution, "register_verified", register)
    execution.finish(paths, document, receipt, tmp_path / "engine", tmp_path)
    assert receipt["status"] == expected
    assert all("registration_evidence" not in job for job in receipt["engine_result"]["jobs"])
    if invalid:
        assert receipt["verification"] == "failed"
        assert {
            "raw": "Raw archives changed",
            "submission": "identity differs",
            "job": "identity differs",
            "missing": "Missing normalization registration evidence",
            "runtime": "Engine runtime differs",
        }[invalid] in receipt["error"]
    assert receipt["counts"]["registered"] == count
    assert bool(registered) is (count > 0 or registration == "pending")
    assert ("recovery" in receipt) == (count == 0)


def test_foreground_passes_result_file_and_captures_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = Mock()
    process.wait.return_value = 0
    import io

    process.stderr, process.stdout = io.BytesIO(), io.BytesIO()
    popen = Mock(return_value=process)
    monkeypatch.setattr(execution.subprocess, "Popen", popen)
    monkeypatch.setattr(
        execution.os, "environ", {"OTHER": "keep", "FINTHESIS_MONITOR_DIR": "stale"}
    )
    argv = ["fixture", "--result-file", str(tmp_path / "result.json")]
    assert execution.run_process(argv, tmp_path, tmp_path) == (0, False)
    assert popen.call_args.args[0][-2:] == ["--result-file", str(tmp_path / "result.json")]
    assert popen.call_args.kwargs == {
        "cwd": tmp_path,
        "env": {"OTHER": "keep"},
        "stdout": execution.subprocess.PIPE,
        "stderr": execution.subprocess.PIPE,
        "start_new_session": True,
    }


def test_prepared_file_uses_content_and_detects_ambiguity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    recipe = tmp_path / "recipes" / "name.toml"
    recipe.parent.mkdir()
    recipe.write_text("version = 1\n")
    assert run_reference("name", recipe) == (recipe, False)
    source = tmp_path / "name"
    source.write_text('{"kind": "normalization_batch"}')
    with pytest.raises(ConfigurationNameError, match="Ambiguous"):
        run_reference("name", recipe)
    assert run_reference("./name", recipe) == (source, True)


@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {
            "registration_version": 2,
            "schema_version": 1,
            "operation": "normalize",
            "verified": True,
        },
    ],
)
def test_missing_or_unsupported_engine_registration(value: object, tmp_path: Path) -> None:
    with pytest.raises(FinThesisError, match="registration evidence"):
        registration_evidence(value, tmp_path, raw=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("transaction", ["rolled_back", "uncertain", "committed"])
async def test_interruption_reports_registration_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transaction: str
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    receipt: dict[str, Any] = {
        "execution_id": "retained",
        "registry_id": "fixture",
        "allow_partial": False,
        "submitted_sha256": "a" * 64,
        "environment": "testing",
        "normalization": "complete",
        "publication": "committed",
        "verification": "verified",
    }
    phases: list[str] = []

    async def interrupted(*args: object, **kwargs: Any) -> None:
        kwargs["progress"]("sqlite_writer_wait")
        (tmp_path / "registration-result.json").write_text(
            json.dumps(
                {
                    "execution": kwargs["execution"],
                    "registration": "interrupted",
                    "transaction": transaction,
                    "receipt_persisted": True,
                    "registration_phase": "transaction_commit",
                }
            )
        )
        raise asyncio.CancelledError

    monkeypatch.setattr(execution, "register_verified", interrupted)
    with pytest.raises(asyncio.CancelledError):
        await execution.persist_outputs(paths, [{}], tmp_path, receipt, phases.append)
    assert phases == ["register", "register.sqlite_writer_wait"]
    assert receipt["normalization"] == "complete" and receipt["verification"] == "verified"
    assert receipt["status"] == receipt["registration"] == "interrupted"
    assert receipt["transaction"] == transaction and receipt["receipt_persisted"]
    assert receipt["registration_phase"] == "transaction_commit"


def test_named_run_prepares_once_and_submits_exact_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from forge.cli.commands import normalization
    from forge.cli.main import main

    for path in ("forge", "engine", "data/.config/workflows/data_engineering/normalization"):
        (tmp_path / path).mkdir(parents=True)
    (tmp_path / "forge/pyproject.toml").touch()
    recipe = tmp_path / "data/.config/workflows/data_engineering/normalization/demo.toml"
    recipe.write_text("""
version = 1
[interval]
start = 2024-01-01T00:00:00Z
end = 2024-01-02T00:00:00Z
[[requests]]
exchange = "binance"
market_category = "spot"
instrument_type = "spot"
data_type = "trades"
scope = {kind = "instrument", identifier = "BTCUSDT"}
""")
    submission = tmp_path / "frozen-request"
    calls: list[str] = []

    async def prepare(*args: Any, **kwargs: Any) -> dict[str, str]:
        calls.append("prepare")
        submission.write_bytes(b'{"integers":[1727683200000000001]}')
        return {"status": "prepared", "batch_path": str(submission)}

    def execute(_paths: ProjectPaths, source: Path, **kwargs: Any) -> dict[str, Any]:
        calls.append("execute")
        assert source == submission
        assert source.read_bytes() == b'{"integers":[1727683200000000001]}'
        assert kwargs == {"allow_partial": True, "recipe": "demo"}
        return {"status": "partial", "execution_id": "fixture", "registrations": [{}]}

    monkeypatch.setattr(normalization, "cli_execution", Mock(return_value=nullcontext()))
    monkeypatch.setattr(normalization, "prepare_batch", prepare)
    monkeypatch.setattr(normalization, "execute", execute)
    assert (
        main(
            [
                "--project-root",
                str(tmp_path),
                "--json",
                "normalize",
                "run",
                "demo",
                "--testing",
                "--allow-partial",
            ]
        )
        == 0
    )
    assert calls == ["prepare", "execute"]
    assert json.loads(capsys.readouterr().out)["status"] == "partial"


@pytest.mark.asyncio
async def test_register_from_intent_never_runs_processing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge.historical.engine.managed import checksum

    paths = ProjectPaths(tmp_path, tmp_path / "data")
    dataset = tmp_path / "committed"
    dataset.mkdir()
    binary = tmp_path / "finthesis-normalize"
    binary.touch()
    submission = tmp_path / "submitted-batch.json"
    submission.write_text(
        json.dumps(
            {
                "jobs": [{"job_id": 7, "output": {"dataset_path": str(dataset)}}],
            }
        )
    )
    intent = tmp_path / "execution-intent.json"
    intent.write_text(
        json.dumps(
            {
                "operation": "normalize",
                "environment": "production",
                "registry_id": "registry-fixture",
                "execution_id": "power-loss",
                "source_sha256_by_job": {"7": {"fixture": "hash"}},
                "allow_partial": False,
                "submitted_sha256": checksum(submission),
                "executable_sha256": checksum(binary),
            }
        )
    )
    monkeypatch.setattr(
        execution, "run_process", Mock(side_effect=AssertionError("No processing permitted"))
    )
    current = tmp_path / "current-verifier"
    monkeypatch.setattr(execution, "resolve", Mock(return_value=current))
    recheck = Mock(return_value={"path": str(dataset), "expected_raw_sha256": {"fixture": "hash"}})
    monkeypatch.setattr(execution, "committed_job", recheck)

    async def retry(
        _paths: ProjectPaths, outputs: list[dict[str, Any]], **kwargs: Any
    ) -> dict[str, Any]:
        assert outputs == [{"path": str(dataset), "expected_raw_sha256": {"fixture": "hash"}}]
        assert kwargs["execution"]["execution_id"] == "power-loss"
        return {"registration": "registered", "catalogue_dataset_id": 91}

    monkeypatch.setattr(execution, "register_verified", retry)
    monkeypatch.setattr(
        execution, "selected_registry_id", AsyncMock(return_value="registry-fixture")
    )
    assert (await execution.recover(paths, intent, require_all=True))["catalogue_dataset_id"] == 91
    assert recheck.call_args.args[1] == current
    assert recheck.call_args.kwargs["expected_raw"] == {"fixture": "hash"}
    with (
        database_environment(testing=True),
        pytest.raises(FinThesisError, match="original verified database identity"),
    ):
        await execution.recover(paths, intent)
    submission.write_text("{}")
    with pytest.raises(FinThesisError, match="fingerprint"):
        await execution.recover(paths, intent)
