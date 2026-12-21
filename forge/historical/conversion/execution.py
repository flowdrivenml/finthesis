"""Submit pinned per-job documents through the converter's single-job interface."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from forge.historical.conversion.contract import Job
from forge.historical.conversion.evidence import (
    check_source_environment,
    resolve_binding,
)
from forge.historical.conversion.index import read_evidence, verify_retained
from forge.historical.conversion.planning import output_available
from forge.historical.conversion.service import (
    collection_publication_source,
    file_pin,
    retained_collection,
)
from forge.historical.engine.managed import checksum, resolve
from forge.historical.engine.process import (
    EngineOutcomeUnknown,
    Lifecycle,
    joined_io,
    supervise,
)
from forge.historical.engine.work import READY_MESSAGE, WorkIndex, convert_key, output_present
from forge.historical.normalization.execution import run_process, sync_submission
from forge.historical.normalization.service import write_job
from forge.shared import compatibility
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    pinned_registry,
    require_registry,
    selected_registry_id,
)
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def read_pin(
    pin: dict[str, Any], directory: Path, *, expected: str | None = None
) -> tuple[Path, bytes]:
    path = Path(pin["path"])
    if (
        path.parent != directory
        or path.resolve() != path
        or expected is not None
        and path.name != expected
    ):
        raise FinThesisError(f"Invalid retained artifact path: {path}.")
    data = path.read_bytes()
    if pin["sha256"] != file_pin(path, data)["sha256"]:
        raise FinThesisError(f"Retained artifact changed: {path}.")
    return path, data


def supports_evidence(executable: Path) -> bool:
    """Pre-upgrade pipeline attempts retain the original converter executable."""
    command = subprocess.run(
        [str(executable), "--help"], check=True, capture_output=True, timeout=15
    )
    return b"--registration-result" in command.stdout


def legacy_index(receipt: dict[str, Any]) -> bool:
    version = receipt.get("engine_index_version")
    if version is None and "--registration-result" not in receipt.get("argv", []):
        return True
    if type(version) is not int or version != 1:
        raise FinThesisError("Missing or unsupported Engine conversion index version.")
    return False


async def verify_reused_conversion(
    binary: Path,
    pinned: dict[str, Any],
    previous: dict[str, Any],
) -> dict[str, Any]:
    submission, previous_submission = read_pin(
        previous["submission"],
        Path(previous["result_path"]).parent,
        expected="submitted-job.json",
    )
    canonical = Job.model_validate_json(previous_submission)
    publication = await verify_retained(
        binary, submission, canonical, pinned, legacy=legacy_index(previous)
    )
    saved = previous["publication"]
    if any(saved[key] != publication[key] for key in ("manifest", "fingerprints", "events")) or any(
        publication.get(key) != value for key, value in saved.items()
    ):
        raise FinThesisError("Canonical conversion evidence changed.")
    return publication


async def require_live_prepared_inputs(paths: ProjectPaths, registry: str, ids: set[int]) -> None:
    with pinned_registry(registry):
        async with database_connection(database_dsn(paths.root)) as connection:
            cursor = await connection.execute(
                """SELECT publication_id FROM historical_publication_invalidations
                   WHERE publication_id IN (SELECT value FROM json_each(?))
                   UNION SELECT publication_id FROM historical_publication_supersessions
                   WHERE publication_id IN (SELECT value FROM json_each(?)) AND state IN ('retiring','removed')""",
                (sorted(ids), sorted(ids)),
            )
            invalid = [row[0] for row in await cursor.fetchall()]
    if invalid:
        raise FinThesisError(
            f"Prepared conversion references retired testing publications: {sorted(invalid)}."
        )


async def execute(
    paths: ProjectPaths,
    source: Path,
    *,
    embedded: bool = False,
    executable: Path | None = None,
    lifecycle: Lifecycle = lambda _: None,
) -> dict[str, Any]:
    collection, document, report = await joined_io(lambda: retained_collection(source))
    pins = document["pins"]
    direct = collection_publication_source(document)
    if direct is not None:
        check_source_environment(direct)
    resolving = perf_counter()
    require_registry(document, await selected_registry_id(paths.root))
    registry_seconds = perf_counter() - resolving
    result = {
        "status": "blocked",
        "environment": document["environment"],
        "registry_id": document["registry_id"],
        "execution": "not_started",
        "collection_path": str(collection),
        "report_path": report["report_path"],
        "compatibility": "not_validated",
        "blockers": document["compatibility_blockers"],
    }
    if direct is not None:
        result["publication_source"] = direct.model_dump(mode="json")
    from forge.historical.conversion.recipes import Recipe
    from forge.orchestration.registry import current_execution, recipe_evidence, retain_recipe
    from forge.shared.identity import RunOperation

    execution = current_execution()
    if (
        execution is not None
        and execution.operation == RunOperation.CONVERT
        and not recipe_evidence()
        and (recipe_pin := pins.get("recipe_snapshot"))
    ):
        _, original = await joined_io(
            read_pin, recipe_pin, collection.parent, expected="recipe.toml"
        )
        import tomllib

        recipe = Recipe.model_validate(tomllib.loads(original.decode()))
        await joined_io(
            retain_recipe,
            RunOperation.CONVERT,
            Path(report["recipe_path"]),
            original,
            effective=recipe.model_dump(mode="json"),
            family="conversion",
        )
    entries: list[dict[str, Any]] = document["jobs"]
    if source != collection:
        entries = [entry for entry in entries if entry["path"] == str(source)]
        if len(entries) != 1:
            raise FinThesisError("Per-job document is absent from the retained collection.")
    prepared: list[tuple[Job, bytes, dict[str, Any]]] = []
    sources = {item["registry_publication_id"]: item for item in document["sources"]}
    external = document["external_reference"]
    for entry in entries:
        _, submitted = read_pin(entry, collection.parent, expected=f"job-{entry['job_id']}.json")
        try:
            job = Job.model_validate_json(submitted)
        except ValidationError as error:
            raise FinThesisError(
                f"Invalid prepared conversion job {entry['path']}; re-prepare with Forge: {error}"
            ) from error
        pinned = sources[entry["source_registry_publication_id"]]
        if (
            job.job_id != entry["job_id"]
            or job.input_merge != pinned["root"]
            or job.source.merge_job_id != int(pinned["engine_publication_id"])
            or job.output.dataset_path != entry["output"]
            or Path(job.output.dataset_path) != paths.datasets_dir / "converted" / str(job.job_id)
            or job.conversion.reference_merge != (external["root"] if external else None)
        ):
            raise FinThesisError(
                "Submitted conversion job disagrees with its pinned inputs and destination."
            )
        prepared.append((job, submitted, pinned))
    if result["blockers"]:
        return {**result, "not_attempted_job_ids": [job.job_id for job, _, _ in prepared]}
    input_ids = {pinned["registry_publication_id"] for _, _, pinned in prepared}
    if external:
        input_ids.add(external["registry_publication_id"])
    if direct is not None:
        with pinned_registry(document["registry_id"]):
            async with (
                database_connection(database_dsn(paths.root)) as connection,
                connection.transaction(readonly=True),
            ):
                publication = await resolve_binding(
                    connection, direct, check_files=True, paths=paths, engine_admission=True
                )
        if len(prepared) != 1 or any(
            pinned["registry_publication_id"] != publication.id
            or job.input_merge != str(publication.root)
            or job.source.merge_job_id != int(publication.engine_id)
            or job.source.manifest_sha256 != direct.manifest_sha256
            or job.source.publication_checksums_sha256 != direct.publication_checksums_sha256
            for job, _, pinned in prepared
        ):
            raise FinThesisError("Prepared job disagrees with the bound registry publication.")
    await require_live_prepared_inputs(paths, document["registry_id"], input_ids)

    binary = executable or resolve(paths, "convert")
    if pins["executable"] != {"path": str(binary), "sha256": checksum(binary)}:
        raise FinThesisError("Managed converter changed since preparation. Prepare again.")
    legacy = bool(executable and not await joined_io(supports_evidence, executable))
    current = resolve(paths, "convert") if legacy else binary
    completed: list[dict[str, Any]] = []
    resolutions = {entry["job_id"]: entry.get("reference_resolution") for entry in entries}
    recovered: dict[str, dict[str, Any]] = {}
    for job, submitted, pinned in prepared:
        recovered.clear()
        resolution = resolutions[job.job_id]
        resolution_fields = {"reference_resolution": resolution} if resolution else {}
        directory = paths.runs_dir / f"convert-execute-{uuid4().hex}"
        index = WorkIndex(paths.root, document["registry_id"], "convert", directory.name)
        key = convert_key(
            document["registry_id"], pins["executable"]["sha256"], job.model_dump(mode="json")
        )
        result_path = directory / "execution-result.json"

        async def recover_candidate(work_key: str, owner: str, intent: Path) -> None:
            retained = json.loads(await joined_io(intent.read_bytes))
            if (
                retained["work_key"] != work_key
                or owner != intent.parent.name
                or retained["executable_sha256"] != pins["executable"]["sha256"]
                or retained.get("registry_id") != document["registry_id"]
            ):
                raise FinThesisError("Retained conversion intent disagrees with work ownership.")
            recovered_binary = compatibility.existing_name(intent.parent / "finthesis-convert")
            if checksum(recovered_binary) != retained["executable_sha256"]:
                raise FinThesisError("Pinned conversion executable changed.")
            submission, payload = read_pin(
                retained["submission"], intent.parent, expected="submitted-job.json"
            )
            canonical = Job.model_validate_json(payload)
            if (
                convert_key(
                    document["registry_id"],
                    retained["executable_sha256"],
                    canonical.model_dump(mode="json"),
                )
                != work_key
            ):
                raise FinThesisError("Retained conversion job disagrees with work key.")
            if legacy_index(retained) != legacy:
                raise FinThesisError("Retained conversion protocol differs from its executable.")
            lifecycle("verify")
            publication = await verify_retained(
                current,
                submission,
                canonical,
                retained["input"],
                legacy=legacy,
            )
            retained.update(
                status="complete",
                execution="complete",
                compatibility="validated",
                disposition="recovered",
                publication=publication,
                verification="verified",
                indexing="complete",
            )
            recovery_path = intent.with_name("publication-recovery.json")
            retained["result_path"] = str(recovery_path)
            lifecycle("index")
            original = WorkIndex(paths.root, document["registry_id"], "convert", owner)
            await original.complete(work_key, retained, recovery=True)
            write_job(recovery_path, retained, replace_existing=True)
            recovered[owner] = retained

        try:
            await index.recover_committed([key], recover_candidate)
            existing = await index.acquire(
                {
                    key: {
                        "report_path": str(result_path),
                        "path": job.output.dataset_path,
                    }
                }
            )
            if key in existing:
                owner, _, previous = existing[key]
                assert previous is not None
                if recovered.get(owner) == previous and previous["input"] == pinned:
                    publication = previous["publication"]
                else:
                    publication = await verify_reused_conversion(current, pinned, previous)
                if resolution and resolution.get("validation") == "deferred":
                    resolution["validation"] = "verified_reused_output"
                receipt = {
                    **previous,
                    **resolution_fields,
                    "publication": publication,
                    "disposition": "reused",
                    "reuse_message": READY_MESSAGE,
                    "engine_execution_skipped": True,
                    "canonical_result_path": previous["result_path"],
                    "result_path": str(result_path),
                    "requested_output_path": job.output.dataset_path,
                }
                write_job(result_path, receipt)
                completed.append(receipt)
                continue
        except (
            FinThesisError,
            OSError,
            ValueError,
            KeyError,
            subprocess.TimeoutExpired,
        ) as error:
            completed.append(
                {
                    "job_id": job.job_id,
                    "status": "blocked",
                    "execution": "not_started",
                    "error": str(error),
                }
            )
            break
        directory.mkdir(parents=True, exist_ok=False)
        executable = directory / "finthesis-convert"
        shutil.copyfile(binary, executable)
        executable.chmod(0o755)
        if checksum(executable) != pins["executable"]["sha256"]:
            raise FinThesisError("Managed converter changed while being pinned.")
        submission = directory / "submitted-job.json"
        submission.write_bytes(submitted)
        sync_submission(submission)
        argv = [str(executable), "--job", str(submission), "--run"]
        evidence_path = directory / "engine-index.json"
        if not legacy:
            argv.extend(["--registration-result", str(evidence_path)])
        timings = {"registry_resolution": registry_seconds}
        receipt: dict[str, Any] = {
            **resolution_fields,
            **(
                {"engine_index_version": 1, "engine_index_path": str(evidence_path)}
                if not legacy
                else {}
            ),
            "durations_seconds": timings,
            "indexing": "not_started",
            "status": "blocked",
            "work_key": key,
            "registry_id": document["registry_id"],
            "execution": "not_started",
            "job_id": job.job_id,
            "submission": file_pin(submission, submitted),
            "input": pinned,
            "external_reference": external,
            "executable_sha256": pins["executable"]["sha256"],
            "collection_path": str(collection),
            "argv": argv,
            "registration": "not_available",
            "result_path": str(directory / "execution-result.json"),
        }
        if direct is not None:
            receipt["publication_source"] = direct.model_dump(mode="json")
        write_job(directory / "execution-intent.json", receipt)
        try:
            output_available(Path(job.output.dataset_path))
            if checksum(submission) != receipt["submission"]["sha256"]:
                raise FinThesisError("Local submitted job changed before execution.")
            receipt.update(status="failed", execution="running")
            lifecycle("execute")
            started = perf_counter()
            if embedded:
                code, interrupted = await supervise(argv, paths.root, directory)
            else:
                code, interrupted = run_process(argv, paths.root, directory)
            timings["engine_execution"] = perf_counter() - started
            receipt.update(
                exit_code=code,
                execution="interrupted" if interrupted else "failed" if code else "complete",
            )
            if interrupted:
                receipt.update(status="interrupted")
            elif not code:
                lifecycle("engine_evidence")
                started = perf_counter()
                receipt.update(
                    compatibility="validated", publication_committed=True, indexing="preparing"
                )
                publication = (
                    await verify_retained(current, submission, job, pinned, legacy=True)
                    if legacy
                    else await joined_io(read_evidence, evidence_path, job, pinned)
                )
                timings["engine_evidence"] = perf_counter() - started
                if resolution:
                    resolution["validation"] = "passed"
                receipt.update(status="complete", verification="verified", publication=publication)
            elif code == 3 and not legacy:
                reason = (directory / "engine-stderr.log").read_text(errors="replace")[-2000:]
                if resolution:
                    resolution["validation"] = "failed"
                receipt.update(status="blocked", execution="not_started", error=reason)
            else:
                receipt["error"] = (
                    "Converter returned a nonzero exit code. Inspect retained engine logs."
                )
        except EngineOutcomeUnknown:
            raise
        except (KeyboardInterrupt, asyncio.CancelledError):
            receipt.update(status="interrupted")
            if receipt["execution"] != "complete":
                receipt["execution"] = "interrupted"
        except (
            FinThesisError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.TimeoutExpired,
        ) as error:
            receipt["error"] = str(error)
        if receipt["status"] == "complete":
            lifecycle("index")
            receipt["indexing"] = "registering"
            started = perf_counter()
            try:
                write_job(result_path, {**receipt, "status": "indexing"})
                timings["pre_index_receipt"] = perf_counter() - started
                started = perf_counter()
                await index.complete(key, {**receipt, "indexing": "complete"})
                receipt["indexing"] = "complete"
            except (FinThesisError, OSError, KeyboardInterrupt, asyncio.CancelledError) as error:
                interrupted = isinstance(error, (KeyboardInterrupt, asyncio.CancelledError))
                receipt.update(
                    status="interrupted" if interrupted else "failed",
                    indexing="uncertain",
                    error=str(error) or "Conversion indexing interrupted.",
                )
                try:
                    record = (await index.peek([key])).get(key)
                    if record and record[0] == directory.name:
                        receipt["indexing"] = "complete" if record[2] else "pending_recovery"
                except (OSError, FinThesisError):
                    pass
            timings["sqlite_index"] = perf_counter() - started
        elif not await joined_io(output_present, Path(job.output.dataset_path)):
            await index.release([key])
        else:
            receipt.update(indexing="pending_recovery")
        try:
            lifecycle("persist_receipt")
            started = perf_counter()
            write_job(result_path, receipt, replace_existing=True)
            timings["receipt_persistence"] = perf_counter() - started
            receipt["receipt_persistence"] = "complete"
        except OSError as error:
            receipt.update(status="failed", receipt_persistence="failed", error=str(error))
        completed.append(receipt)
        if receipt["status"] != "complete":
            break
    return {
        **result,
        "status": next(
            (item["status"] for item in completed if item["status"] != "complete"), "complete"
        ),
        "execution": completed[-1]["execution"],
        "jobs": completed,
        "not_attempted_job_ids": [job.job_id for job, _, _ in prepared[len(completed) :]],
        "disposition": "reused"
        if all(job.get("disposition") == "reused" for job in completed)
        else "new",
        "compatibility": "validated"
        if (
            len(completed) == len(prepared)
            and all(item.get("compatibility") == "validated" for item in completed)
        )
        else "not_validated",
    }
