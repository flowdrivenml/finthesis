"""Execute immutable submitted JSON using the managed Rust engine, without a recipe."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from forge.historical.engine import monitor
from forge.historical.engine.managed import checksum, resolve, supervised
from forge.historical.engine.process import (
    Lifecycle,
    ProcessControl,
    check,
    controlled_thread,
    joined_io,
    supervise,
)
from forge.historical.engine.runtime import inspect_runtime
from forge.historical.engine.work import READY_MESSAGE, WorkIndex, normalize_key
from forge.historical.normalization.datasets import pin_raw_inputs, register_verified
from forge.historical.normalization.evidence import (
    REGISTRATION_VERSION,
    bind_job,
    registration_evidence,
    verify,
)
from forge.historical.normalization.provenance import record_job_inputs
from forge.historical.normalization.service import write_job
from forge.historical.profiles.service import discover, discover_at, kind_of
from forge.shared import compatibility
from forge.shared.database.connection import (
    database_flag,
    database_purpose,
    is_testing,
    pinned_registry,
    require_registry,
    selected_registry_id,
)
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def _capture(stream: Any, path: Path, *, limit: int = 16 * 1024 * 1024) -> None:
    """Drain every byte while bounding retained logs and resident buffers."""
    with stream, contextlib.ExitStack() as stack:
        output = None
        with contextlib.suppress(OSError):
            output = stack.enter_context(path.open("wb", buffering=0))
        while chunk := stream.read(65536):
            if output is not None and limit:
                try:
                    limit -= output.write(chunk[:limit])
                except OSError:
                    # Continue draining if optional diagnostic storage fails.
                    output = None


def profile_inventory(paths: ProjectPaths, historical: Path | None) -> list[dict[str, Any]]:
    return discover(paths) if historical is None else discover_at(historical / "profiles")


def execute(
    paths: ProjectPaths,
    source: Path,
    *,
    allow_partial: bool = False,
    recipe: str | None = None,
    lifecycle: Lifecycle = lambda _: None,
) -> dict[str, Any]:
    return asyncio.run(
        execute_async(
            paths,
            source,
            allow_partial=allow_partial,
            recipe=recipe,
            standalone=True,
            lifecycle=lifecycle,
        )
    )


async def execute_async(
    paths: ProjectPaths,
    source: Path,
    *,
    allow_partial: bool = False,
    recipe: str | None = None,
    standalone: bool = False,
    directory: Path | None = None,
    historical_root: Path | None = None,
    executable: Path | None = None,
    lifecycle: Lifecycle = lambda _: None,
    expected_raw: dict[str, tuple[int, str]] | None = None,
) -> dict[str, Any]:
    binary = executable or resolve(paths)
    operation = directory or paths.runs_dir / f"normalize-execute-{uuid4().hex}"
    operation.mkdir(parents=True, exist_ok=False)
    expected_binary = checksum(binary)
    pinned_binary = operation / "finthesis-normalize"
    shutil.copyfile(binary, pinned_binary)
    pinned_binary.chmod(0o755)
    if checksum(pinned_binary) != expected_binary:
        raise FinThesisError("Managed executable changed during execution preparation.")
    binary = pinned_binary
    protocol_argv = [str(binary), "--protocol"]
    protocol = (
        supervised(protocol_argv, cwd=paths.root)
        if standalone
        else await check(protocol_argv, paths.root, operation, "protocol")
    )
    capabilities: dict[str, Any] = json.loads(protocol.stdout) if protocol.returncode == 0 else {}
    if 4 not in capabilities.get("batch_schema_versions", []) or not capabilities.get(
        "result_file"
    ):
        raise FinThesisError(
            "Run ft engine build normalize to install the managed result protocol."
        )
    registration_version = capabilities.get("registration_version")
    legacy = registration_version is None and executable is not None
    if not legacy and (
        type(registration_version) is not int or registration_version != REGISTRATION_VERSION
    ):
        raise FinThesisError(
            "Run ft engine build normalize to install the supported registration evidence protocol."
        )
    submission = operation / "submitted-batch.json"
    # read_bytes preserves all edits and integer/decimal lexical representations.
    await joined_io(lambda: submission.write_bytes(source.read_bytes()))
    prepared = source.parent / "prepare-report.json"
    evidence: dict[str, Any] = json.loads(prepared.read_text()) if prepared.is_file() else {}
    from forge.orchestration.registry import inherit_recipe
    from forge.shared.identity import RunOperation

    await joined_io(inherit_recipe, RunOperation.NORMALIZE, evidence.get("recipe_evidence", {}))
    origin = evidence.get("configuration_origin")
    if origin is not None:
        runtime = source.parent / str(evidence.get("configuration_filename", "general.toml"))
        historical_root = source.parent / "historical"
    else:
        runtime = paths.runtime_config("normalize", historical_root)
    config = operation / runtime.name
    shutil.copyfile(runtime, config)
    historical = operation / "historical"
    profile_evidence: list[dict[str, Any]] = []
    for item in profile_inventory(paths, historical_root):
        original = Path(item["location"])
        target = historical / "profiles" / kind_of(item["id"]) / original.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, target)
        fingerprint = checksum(target)
        if fingerprint != item["sha256"]:
            raise FinThesisError("Profile changed while freezing execution interpretation.")
        profile_evidence.append({"id": item["id"], "sha256": fingerprint})
    try:
        parsed: object = json.loads(submission.read_bytes())
    except ValueError as error:
        raise FinThesisError(f"Invalid prepared normalization batch: {error}") from error
    if not isinstance(parsed, dict):
        raise FinThesisError("Expected a prepared normalization batch object.")
    document = cast(dict[str, Any], parsed)
    if document.get("status") != "prepared":
        raise FinThesisError("Only fully prepared normalization requests can be executed.")
    registry = await selected_registry_id(paths.root)
    requested_sha = checksum(submission)
    config_sha = checksum(config)
    if evidence:
        if evidence.get("registry_id") is not None:
            require_registry(evidence, registry)
        elif not is_testing():
            raise FinThesisError("Prepare this normalization batch again in production.")
        if (
            evidence.get("profile_evidence") != profile_evidence
            or evidence.get("configuration_sha256") != config_sha
            or evidence.get("executable_sha256", expected_binary) != expected_binary
            or evidence.get("submitted_sha256", requested_sha) != requested_sha
        ):
            raise FinThesisError(
                "The batch, executable, profiles or runtime changed after preparation. Prepare the recipe again."
            )
    argv = [
        str(binary),
        "--batch",
        str(submission),
        "--project-root",
        str(paths.root),
        "--config",
        str(config),
        "--profiles-root",
        str(historical),
    ]
    validation_argv = [
        str(binary),
        "--validate-batch",
        str(submission),
        "--project-root",
        str(paths.root),
        "--config",
        str(config),
        "--profiles-root",
        str(historical),
    ]
    validation = (
        supervised(validation_argv, cwd=paths.root)
        if standalone
        else await check(validation_argv, paths.root, operation, "validation")
    )
    if validation.returncode:
        raise FinThesisError(f"Production batch validation failed: {validation.stdout}")
    if "exact_raw_inputs" in evidence:
        retained_raw = {
            path: (entry[0], entry[1]) for path, entry in evidence["exact_raw_inputs"].items()
        }
        if expected_raw is not None and expected_raw != retained_raw:
            raise FinThesisError("Conflicting exact archive selections in prepared evidence.")
        expected_raw = retained_raw
    with pinned_registry(registry):
        pinned_raw, source_ids = await pin_raw_inputs(
            paths, document["jobs"], expected=expected_raw
        )
    runtime_settings = await joined_io(inspect_runtime, paths, "normalize", config, binary)
    requested: list[dict[str, Any]] = document["jobs"]
    keys = {
        str(job["job_id"]): normalize_key(
            registry,
            expected_binary,
            document,
            job,
            pinned_raw[str(job["job_id"])],
            runtime_settings,
            profile_evidence,
        )
        for job in requested
    }
    if len(set(keys.values())) != len(keys):
        raise FinThesisError("The submitted batch repeats equivalent normalization jobs.")
    index = WorkIndex(paths.root, registry, "normalize", operation.name)

    async def recover_candidate(_key: str, _owner: str, intent: Path) -> None:
        await recover(paths, intent, require_all=True, lifecycle=lifecycle)

    await index.recover_committed(keys.values(), recover_candidate)
    existing = await index.acquire(
        {
            keys[str(job["job_id"])]: {
                "path": str(paths.root / job["output"]["dataset_path"]),
                "report_path": str(operation / "execution-result.json"),
            }
            for job in requested
        }
    )
    owned = [key for key in keys.values() if key not in existing]
    ready: dict[str, dict[str, Any]] = {}
    missing: list[dict[str, Any]] = []
    try:
        verifier = await joined_io(resolve, paths) if legacy else binary
        for job in requested:
            job_id = str(job["job_id"])
            if keys[job_id] in existing:
                _, _, original = existing[keys[job_id]]
                assert original is not None
                await verify_reuse(paths, index, original, pinned_raw[job_id], verifier)
                ready[job_id] = original
                continue
            for name in ("dataset_path", "staging_path"):
                destination = paths.root / job["output"][name]
                if destination.exists() or destination.is_symlink():
                    raise FinThesisError(f"Execution output already exists: {destination}")
            missing.append(job)
    except BaseException:
        await index.release(owned)
        raise
    if len(missing) != len(requested):
        submission.rename(operation / "requested-batch.json")
        subset: dict[str, Any] = {**document, "jobs": missing}
        write_job(submission, subset)
        document = subset
    source_path = await joined_io(source.resolve)
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "environment": database_purpose(),
        "registry_id": registry,
        "execution_id": operation.name,
        "operation": "normalize",
        "run_id": document["run_id"],
        "recipe": recipe,
        "allow_partial": allow_partial,
        "source_sha256_by_job": pinned_raw,
        "source_archive_ids": source_ids,
        "registration_version": registration_version,
        "registration": "not_started",
        "verification": "not_started",
        **{key: evidence[key] for key in ("prerequisites", "specifications") if key in evidence},
        "requested_sha256": requested_sha,
        "work_keys": keys,
        "reused_outputs": ready,
        "execution_receipt": str(operation / "execution-intent.json"),
        "report_path": str(operation / "execution-result.json"),
        "engine_result_path": str(operation / "engine-result.json"),
        "submission_path": str(submission),
        "submitted_source": str(source_path),
        "submitted_sha256": checksum(submission),
        "configuration_sha256": config_sha,
        "configuration_path": str(config),
        "configuration_origin": origin or str(runtime),
        "effective_runtime": runtime_settings,
        "profiles": profile_evidence,
        "executable_sha256": expected_binary,
        "started_at": datetime.now(UTC).isoformat(),
        "normalization": "running",
        "registrations": [],
    }
    sync_submission(submission)
    write_job(operation / "execution-intent.json", receipt)
    if not missing:
        receipt.update(
            status="complete",
            normalization="not_started",
            verification="verified",
            registration="registered",
            jobs=[],
            counts={"requested": 0, "successful": 0, "failed": 0},
        )
        add_reused(receipt, ready)
        write_job(operation / "execution-result.json", receipt)
        return receipt
    pins_path = operation / "raw-pins.json"
    write_job(pins_path, {str(job["job_id"]): pinned_raw[str(job["job_id"])] for job in missing})
    raw_args = ["--raw-pins", str(pins_path), "--raw-root", str(paths.raw_dir)]
    if legacy:
        # A retained pipeline must run its original executable. A current Rust
        # validator authenticates inputs before that executable can publish.
        try:
            code, interrupted = await supervise(
                [str(verifier), *validation_argv[1:], *raw_args],
                paths.root,
                operation,
                log_prefix="legacy-input-validation",
                preflight=True,
            )
            if interrupted:
                raise asyncio.CancelledError
            if code:
                raise FinThesisError(
                    f"Rust could not verify the retained batch inputs. Inspect {operation}/legacy-input-validation-stderr.log."
                )
        except BaseException:
            await index.release(owned)
            raise
    else:
        argv.extend(["--registration-evidence", *raw_args])
    argv.extend(["--result-file", receipt["engine_result_path"]])
    if capabilities.get("managed_output"):
        argv.append("--managed-output")
    try:
        lifecycle("execute")
        engine_started = time.monotonic_ns()
        if standalone:
            code, interrupted = run_process(argv, paths.root, operation)
        else:
            code, interrupted = await supervise(argv, paths.root, operation)
    except OSError as error:
        receipt.update(status="failed", normalization="failed", error=str(error))
        write_job(operation / "execution-result.json", receipt)
        await index.release(owned)
        return receipt
    receipt["engine_elapsed_ms"] = (time.monotonic_ns() - engine_started) // 1_000_000
    receipt["exit_code"] = code
    receipt["engine_finished_at"] = datetime.now(UTC).isoformat()
    receipt["finished_at"] = receipt["engine_finished_at"]
    receipt["normalization"] = (
        "interrupted" if interrupted else "complete" if code == 0 else "failed"
    )
    diagnostic = operation / "engine-stderr.log"
    if diagnostic.is_file():
        receipt["engine_diagnostics_path"] = str(diagnostic)
    write_job(operation / "engine-outcome.json", receipt)
    try:
        await finish_async(
            paths, document, receipt, verifier, operation, lifecycle=lifecycle, legacy=legacy
        )
    except (KeyboardInterrupt, asyncio.CancelledError):
        if receipt.get("verification") == "receiving_evidence":
            receipt["verification"] = "interrupted"
        receipt.update(
            status="interrupted",
            recovery=recovery_command(operation / "execution-intent.json"),
        )
    receipt["finished_at"] = datetime.now(UTC).isoformat()
    add_reused(receipt, ready)
    write_job(operation / "execution-result.json", receipt)
    for job in missing:
        path = paths.root / job["output"]["dataset_path"]
        key = keys[str(job["job_id"])]
        if receipt.get("registration") == "registered" and str(path) in receipt.get(
            "publications", {}
        ):
            entry = next(item for item in receipt["jobs"] if item["path"] == str(path))
            await index.complete(
                key,
                {
                    "path": str(path),
                    "entry": entry,
                    "execution_id": operation.name,
                    "submission_path": str(submission),
                    "submitted_sha256": receipt["submitted_sha256"],
                    "publications": {str(path): receipt["publications"][str(path)]},
                },
            )
        elif not path.exists() and not path.is_symlink():
            await index.release([key])
    return receipt


async def verify_retained(
    paths: ProjectPaths,
    batch: dict[str, Any],
    job: dict[str, Any],
    submission: str,
    expected_raw: dict[str, str],
    verifier: Path,
) -> dict[str, Any]:
    return await controlled_thread(
        lambda control: committed_job(
            paths,
            verifier,
            batch,
            job,
            submission,
            expected_raw=expected_raw,
            control=control,
        )
    )


async def verify_reuse(
    paths: ProjectPaths,
    index: WorkIndex,
    original: dict[str, Any],
    expected_raw: dict[str, str],
    verifier: Path,
) -> None:
    source = Path(original["submission_path"])
    data = await joined_io(source.read_bytes)
    if hashlib.sha256(data).hexdigest() != original["submitted_sha256"]:
        raise FinThesisError("Canonical normalization submission changed.")
    batch = json.loads(data)
    job = next(
        (entry for entry in batch["jobs"] if entry["job_id"] == original["entry"]["job_id"]),
        None,
    )
    if job is None:
        raise FinThesisError("Canonical job is absent from its submitted batch.")
    verified = await verify_retained(
        paths, batch, job, original["submitted_sha256"], expected_raw, verifier
    )
    if (
        verified["path"] != original["path"]
        or verified["manifest_sha256"] != original["entry"]["manifest_sha256"]
    ):
        raise FinThesisError("Canonical normalization manifest changed.")
    await index.verify_registered(original, original["path"], verified["inventory_sha256"])


def add_reused(receipt: dict[str, Any], reused: dict[str, dict[str, Any]]) -> None:
    if not reused:
        return
    counts = receipt["counts"]
    counts.update(reused=len(reused), executed=counts["requested"])
    counts["requested"] += len(reused)
    counts["successful"] += len(reused)
    receipt["disposition"] = "mixed" if counts["executed"] else "reused"
    if not counts["executed"]:
        receipt["reuse_message"] = READY_MESSAGE
    for requested_id, original in reused.items():
        path = original["path"]
        receipt["jobs"].append(
            {
                **original["entry"],
                "disposition": "reused",
                "requested_job_id": int(requested_id),
                "canonical_execution_id": original["execution_id"],
            }
        )
        publication = original["publications"][path]
        receipt.setdefault("publications", {})[path] = publication
        receipt.setdefault("catalogue_dataset_ids", {}).update(publication["files"])
    counts["registered"] = len(receipt["catalogue_dataset_ids"])
    counts["reused_files"] = sum(
        len(item["publications"][item["path"]]["files"]) for item in reused.values()
    )


def sync_submission(submission: Path) -> None:
    with submission.open("rb") as artifact:
        os.fsync(artifact.fileno())
    parent = os.open(submission.parent.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def run_process(argv: list[str], root: Path, operation: Path) -> tuple[int, bool]:
    process = subprocess.Popen(
        argv,
        cwd=root,
        env=monitor.environment(argv, root, operation, execute=True),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    readers: list[threading.Thread] = []
    for stream, name in (
        (process.stdout, "engine-stdout.log"),
        (process.stderr, "engine-stderr.log"),
    ):
        reader = threading.Thread(target=_capture, args=(stream, operation / name), daemon=True)
        reader.start()
        readers.append(reader)
    interrupted = False
    try:
        code = process.wait()
    except KeyboardInterrupt:
        interrupted = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        code = process.returncode
    finally:
        for reader in readers:
            reader.join(timeout=10)
    return code, interrupted or code in {
        130,
        -signal.SIGINT,
        -signal.SIGTERM,
        -signal.SIGKILL,
        -signal.SIGHUP,
    }


def committed_job(
    paths: ProjectPaths,
    binary: Path,
    document: dict[str, Any],
    job: dict[str, Any],
    submitted_sha256: str,
    *,
    expected_raw: dict[str, str] | None = None,
    control: ProcessControl | None = None,
) -> dict[str, Any]:
    """Recheck a retained publication with Rust, never on a current fresh execution."""
    dataset = paths.root / job["output"]["dataset_path"]
    evidence = verify(paths, dataset, binary=binary, raw=expected_raw is not None, control=control)
    return bind_job(paths, document, job, submitted_sha256, evidence, expected_raw)


def finish(
    paths: ProjectPaths,
    document: dict[str, Any],
    receipt: dict[str, Any],
    binary: Path,
    directory: Path,
) -> None:
    asyncio.run(finish_async(paths, document, receipt, binary, directory))


def read_result(path: Path) -> tuple[dict[str, Any], list[object]]:
    # Keep one authoritative inventory in the retained Engine result. The public
    # run summary needs only the operation outcome and its small per-job records.
    parsed: object = json.loads(path.read_bytes())
    if not isinstance(parsed, dict):
        raise FinThesisError("Invalid Engine normalization result envelope.")
    result = cast(dict[str, Any], parsed)
    if not isinstance(result.get("jobs"), list):
        raise FinThesisError("Invalid Engine normalization result envelope.")
    inputs: list[object] = []
    for job in result["jobs"]:
        if not isinstance(job, dict):
            raise FinThesisError("Invalid Engine normalization job result.")
        inputs.append(cast(dict[str, Any], job).pop("registration_evidence", None))
    return result, inputs


REGISTRATION_FIELDS = (
    "registration",
    "registration_receipt",
    "registration_phase",
    "registration_timings_ms",
    "transaction",
    "receipt_persisted",
)


def registration_outcome(receipt: dict[str, Any], result: dict[str, Any]) -> None:
    receipt.update({key: result[key] for key in REGISTRATION_FIELDS if key in result})
    if result.get("error"):
        receipt["registration_error"] = result["error"]


async def persist_outputs(
    paths: ProjectPaths,
    verified: list[dict[str, Any]],
    directory: Path,
    receipt: dict[str, Any],
    lifecycle: Lifecycle,
    *,
    register: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Record the boundary between Engine success and registry persistence."""

    def progress(phase: str) -> None:
        receipt.update(registration="registering", registration_phase=phase)
        lifecycle(f"register.{phase}")

    output = directory / "registration-result.json"
    receipt.update(
        registration="preparing",
        registration_phase="preparing",
        registration_receipt=str(output),
        transaction="not_started",
        receipt_persisted=False,
    )
    execution = {
        key: receipt[key]
        for key in (
            "execution_id",
            "submitted_sha256",
            "allow_partial",
            "environment",
            "registry_id",
        )
        if key in receipt
    }
    try:
        lifecycle("register")
        registration = await (register or register_verified)(
            paths,
            verified,
            receipt_directory=directory,
            execution=execution,
            progress=progress,
        )
    except (KeyboardInterrupt, asyncio.CancelledError):
        receipt.update(registration="interrupted", status="interrupted")
        if receipt["registration_phase"] not in {
            "preparing",
            "registry_identity",
            "metadata_preparation",
        }:
            receipt["transaction"] = "uncertain"
        with contextlib.suppress(OSError, ValueError, AttributeError):
            retained: dict[str, Any] = json.loads(await joined_io(output.read_bytes))
            if retained.get("execution") == execution:
                registration_outcome(receipt, retained)
        raise
    except (FinThesisError, OSError, ValueError) as error:
        # A failed registration intent write cannot have reached the SQLite writer.
        transaction = "not_started" if receipt["registration_phase"] == "preparing" else "uncertain"
        registration = {
            "registration": "failed",
            "registration_phase": receipt["registration_phase"],
            "error": str(error),
            "registration_receipt": str(output),
            "transaction": transaction,
            "receipt_persisted": False,
        }
    registration_outcome(receipt, registration)
    return registration


async def finish_async(
    paths: ProjectPaths,
    document: dict[str, Any],
    receipt: dict[str, Any],
    binary: Path,
    directory: Path,
    *,
    lifecycle: Lifecycle = lambda _: None,
    legacy: bool = False,
) -> None:
    expected = {job["job_id"]: job for job in document["jobs"]}
    receipt.update(
        status="failed",
        verification="not_started",
        registration="not_started",
        counts={"requested": len(expected), "successful": 0, "failed": 0, "registered": 0},
        jobs=[],
        recovery=recovery_command(directory / "execution-intent.json"),
    )
    engine_result = Path(receipt["engine_result_path"])
    if receipt["normalization"] == "interrupted":
        with contextlib.suppress(OSError, ValueError, FinThesisError):
            receipt["engine_result"], _ = await joined_io(read_result, engine_result)
        receipt["status"] = "interrupted"
        return
    receipt["verification"] = "receiving_evidence"
    lifecycle("verify")
    verified: list[dict[str, Any]] = []
    failures = 0
    try:
        received = time.monotonic_ns()
        result, supplied = await joined_io(read_result, engine_result)
        receipt["evidence_received_at"] = datetime.now(UTC).isoformat()
        receipt["evidence_received_ms"] = (time.monotonic_ns() - received) // 1_000_000
        receipt["engine_result"] = result
        if (
            result["kind"] != "normalization_result"
            or type(result["schema_version"]) is not int
            or result["schema_version"] != 1
            or result["run_id"] != document["run_id"]
        ):
            raise FinThesisError(
                "Engine did not report a definitive outcome for the submitted jobs."
            )
        if result["error"] is not None:
            raise FinThesisError(result["error"]["message"])
        if len(result["jobs"]) != len(expected):
            raise FinThesisError(
                "Engine did not report a definitive outcome for the submitted jobs."
            )
        for job, response in zip(result["jobs"], supplied, strict=True):
            submitted = expected.pop(job["job_id"], None)
            if (
                submitted is None
                or type(job["job_id"]) is not int
                or type(job["dataset_id"]) is not int
                or job["dataset_id"] != submitted["dataset_id"]
            ):
                raise FinThesisError("Unexpected engine job or dataset identity.")
            entry = dict(job, path=str(paths.root / submitted["output"]["dataset_path"]))
            receipt["jobs"].append(entry)
            if job["status"] == "failed" and job["failure"]:
                failures += 1
                entry["registration"] = "omitted"
                if job["failure"]["code"] in {"invalid_job", "output_failure"}:
                    raise FinThesisError(
                        f"Job {job['job_id']} encountered a configuration or publication failure."
                    )
                continue
            if (
                job["status"] != "complete"
                or job["failure"]
                or (Path(job["manifest_path"]) != Path(entry["path"]) / "manifest.json")
            ):
                raise FinThesisError("Invalid success evidence in engine job result.")
            raw = receipt["source_sha256_by_job"][str(job["job_id"])]
            if legacy:
                evidence = await verify_retained(
                    paths, document, submitted, receipt["submitted_sha256"], raw, binary
                )
            else:
                evidence = bind_job(
                    paths,
                    document,
                    submitted,
                    receipt["submitted_sha256"],
                    registration_evidence(response, Path(entry["path"]), raw=True),
                    raw,
                )
            if (
                "effective_runtime" in receipt
                and evidence["effective_runtime"] != receipt["effective_runtime"]
            ):
                raise FinThesisError("Engine runtime differs from the submitted configuration.")
            record_job_inputs(evidence, receipt)
            manifest = evidence["manifest"]
            metrics = manifest.get("processing_metrics", {}).get("counters", {})
            entry.update(
                content_type=manifest.get("content_type"),
                processing_counters={
                    key: metrics[key]
                    for key in ("records_read", "records_rejected")
                    if key in metrics
                },
                verification="verified",
                instrument_namespace=evidence["instrument_namespace"],
                integrity_status=manifest["integrity_status"],
                manifest_sha256=evidence["manifest_sha256"],
                bytes_written=evidence["bytes_written"],
            )
            verified.append(evidence)
        if (receipt["exit_code"] == 0) != (failures == 0) or result["status"] != (
            "failed" if failures else "complete"
        ):
            raise FinThesisError("Engine exit status and structured outcome disagree.")
    except (FinThesisError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        receipt.update(verification="failed", error=str(error))
        receipt["counts"].update(successful=len(verified), failed=failures)
        return
    receipt["counts"].update(successful=len(verified), failed=failures)
    receipt["counts"].update(
        verified_publications=len(verified),
        verified_primary_files=sum(item["manifest"]["files_written"] for item in verified),
    )
    receipt["verification"] = "verified" if verified else "no_successful_outputs"
    if not verified or (failures and not receipt["allow_partial"]):
        receipt["registration"] = "withheld"
        for job in receipt["jobs"]:
            if job.get("verification") == "verified":
                job["registration"] = "withheld"
        return
    receipt["publication"] = "committed"
    registration = await persist_outputs(paths, verified, directory, receipt, lifecycle)
    if registration["registration"] != "registered":
        receipt["registration_error"] = registration["error"]
        return
    ids = registration["catalogue_dataset_ids"]
    publications = registration["publications"]
    for job in receipt["jobs"]:
        if job["path"] in publications:
            job.update(registration="registered", **publications[job["path"]])
    receipt["counts"].update(registered=len(ids), **registration["counts"])
    receipt["catalogue_dataset_ids"] = ids
    receipt["publications"] = publications
    receipt["registrations"] = [
        {
            "registration": "registered",
            "catalogue_dataset_id": dataset_id,
            "path": filepath,
            "state": registration["file_states"][filepath],
        }
        for filepath, dataset_id in ids.items()
    ]
    receipt["status"] = "partial" if failures else "complete"
    receipt.pop("recovery")


def recovery_command(intent: Path) -> str:
    return f"ft normalize register {shlex.quote(str(intent))} {database_flag()}"


async def recover(
    paths: ProjectPaths,
    source: Path,
    *,
    require_all: bool = False,
    lifecycle: Lifecycle = lambda _: None,
) -> dict[str, Any]:
    intent = json.loads(await asyncio.to_thread(source.read_bytes))
    if intent.get("operation") != "normalize":
        raise FinThesisError("Expected a managed normalization execution-intent.json receipt.")
    require_registry(intent, await selected_registry_id(paths.root))
    intent_path = await asyncio.to_thread(source.resolve)
    directory = intent_path.parent
    submission = directory / "submitted-batch.json"
    submitted = await joined_io(submission.read_bytes)
    if hashlib.sha256(submitted).hexdigest() != intent["submitted_sha256"]:
        raise FinThesisError("Recovery submission fingerprint differs from execution intent.")
    document = json.loads(submitted)
    if (
        intent.get("run_id") != document.get("run_id")
        or (
            intent.get("submission_path") is not None
            and Path(intent["submission_path"]) != submission
        )
        or (
            intent.get("execution_receipt") is not None
            and (
                intent.get("execution_id") != directory.name
                or Path(intent["execution_receipt"]) != intent_path
            )
        )
    ):
        raise FinThesisError("Recovery submission identity differs from execution intent.")
    restored = compatibility.existing_name(directory / "finthesis-normalize")
    if require_all and (
        not restored.is_file() or await joined_io(checksum, restored) != intent["executable_sha256"]
    ):
        raise FinThesisError("Pinned normalization executable changed or is unavailable.")
    # The pinned executable identifies the original computation. Never execute it
    # to recover a committed publication, including pre-evidence pipeline attempts.
    lifecycle("verify")
    verifier = await joined_io(resolve, paths)
    verified: list[dict[str, Any]] = []
    try:
        for job in document["jobs"]:
            output = paths.root / job["output"]["dataset_path"]
            if output.exists() or output.is_symlink():
                evidence = await verify_retained(
                    paths,
                    document,
                    job,
                    intent["submitted_sha256"],
                    intent["source_sha256_by_job"][str(job["job_id"])],
                    verifier,
                )
                if (
                    "effective_runtime" in intent
                    and evidence["effective_runtime"] != intent["effective_runtime"]
                ):
                    raise FinThesisError(
                        "Committed runtime differs from the retained configuration."
                    )
                record_job_inputs(evidence, intent)
                verified.append(evidence)
        aliases = intent.get("reused_outputs", {})
        index = WorkIndex(paths.root, intent["registry_id"], "normalize", intent["execution_id"])
        for job_id, original in aliases.items():
            await verify_reuse(
                paths, index, original, intent["source_sha256_by_job"][job_id], verifier
            )
    except (ValueError, KeyError, TypeError) as error:
        raise FinThesisError(f"Invalid normalization recovery evidence: {error}") from error
    if (not verified and not aliases) or (require_all and len(verified) != len(document["jobs"])):
        raise FinThesisError(
            "Required committed outputs are unavailable for registration recovery."
        )
    if not verified:
        return {
            "registration": "registered",
            "verification": "verified",
            "registration_receipt": str(directory / "execution-result.json"),
            "catalogue_dataset_ids": {
                path: file_id
                for item in aliases.values()
                for path, file_id in item["publications"][item["path"]]["files"].items()
            },
        }
    result = await persist_outputs(
        paths, verified, paths.runs_dir / f"normalize-recovery-{uuid4().hex}", intent, lifecycle
    )
    result["verification"] = "verified"
    if require_all:
        # The recovery receipt already retains the complete inventory. Do not copy
        # it into the parent pipeline report on every status update.
        result.pop("evidence", None)
    if result["registration"] == "registered":
        for job in document["jobs"]:
            job_id = str(job["job_id"])
            key = intent.get("work_keys", {}).get(job_id)
            path = str(paths.root / job["output"]["dataset_path"])
            publication = result.get("publications", {}).get(path)
            if key and publication:
                evidence = next(item for item in verified if item["path"] == path)
                await index.complete(
                    key,
                    {
                        "path": path,
                        "execution_id": intent["execution_id"],
                        "submission_path": str(submission),
                        "submitted_sha256": intent["submitted_sha256"],
                        "entry": {
                            **evidence["manifest"],
                            "path": path,
                            "verification": "verified",
                            "status": "complete",
                            "registration": "registered",
                            "manifest_sha256": evidence["manifest_sha256"],
                            "bytes_written": evidence["bytes_written"],
                            **publication,
                        },
                        "publications": {path: publication},
                    },
                    recovery=True,
                )
        for original in aliases.values():
            result["catalogue_dataset_ids"].update(
                original["publications"][original["path"]]["files"]
            )
    if result["registration"] != "registered":
        result["execution_receipt"] = str(intent_path)
        result["recovery"] = recovery_command(intent_path)
    return result


async def preview_reuse(
    paths: ProjectPaths,
    document: dict[str, Any],
    registry: str,
    *,
    binary: Path,
    historical: Path | None,
    expected_raw: dict[str, tuple[int, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Use the same key and readiness checks before materializing a prepared batch."""
    with pinned_registry(registry):
        raw, _ = await pin_raw_inputs(paths, document["jobs"], expected=expected_raw)
    config = paths.runtime_config("normalize", historical)
    settings = await joined_io(inspect_runtime, paths, "normalize", config, binary)
    profiles = [
        {"id": item["id"], "sha256": item["sha256"]}
        for item in profile_inventory(paths, historical)
    ]
    digest = await joined_io(checksum, binary)
    keys = {
        str(job["job_id"]): normalize_key(
            registry,
            digest,
            document,
            job,
            raw[str(job["job_id"])],
            settings,
            profiles,
        )
        for job in document["jobs"]
    }
    index = WorkIndex(paths.root, registry, "normalize", "preview")
    results = await index.peek(keys.values())
    states: dict[str, Any] = {}
    ready: dict[str, dict[str, Any]] = {}
    verifier = await joined_io(resolve, paths) if results else binary
    for job_id, key in keys.items():
        if key not in results:
            states[job_id] = {"work_key": key, "status": "would_execute"}
            continue
        owner, intent, result = results[key]
        if result is None:
            status = (
                "needs_registration_recovery"
                if await joined_io(Path(intent["path"]).is_dir)
                else "in_progress"
            )
            states[job_id] = {"work_key": key, "status": status, "attempt": owner}
            continue
        try:
            await verify_reuse(paths, index, result, raw[job_id], verifier)
        except (FinThesisError, ValueError, OSError, KeyError, TypeError) as error:
            states[job_id] = {"work_key": key, "status": "blocked", "reason": str(error)}
        else:
            states[job_id] = {"work_key": key, "status": "would_reuse", "path": result["path"]}
            ready[job_id] = result
    return states, ready
