"""Bind Engine results to the selected registry and persist them atomically."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from time import perf_counter_ns
from typing import Any
from uuid import uuid4

from forge.datasets.registration import Publication, Timings, prepare_publication, register_files
from forge.historical.archives.selection import ArchiveSelectionError
from forge.historical.archives.storage.acquire import root_key
from forge.historical.archives.storage.files import disk
from forge.historical.normalization.evidence import verify as verify
from forge.historical.normalization.service import write_job
from forge.shared.database.connection import (
    DatabaseError,
    database_connection,
    database_dsn,
    database_purpose,
    registry_id,
    require_registry,
)
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


async def raw_link_map(
    c: AsyncConnection[TupleRow], paths: ProjectPaths, evidence: dict[str, Any]
) -> dict[str, tuple[int, str]]:
    """Bind canonical Engine paths to complete, eligible copies in one indexed lookup."""
    root = paths.raw_dir.resolve()
    wanted: dict[str, str | None] = evidence["raw_sha256"]
    references: dict[str, str] = {}
    for name in wanted:
        path = Path(name)
        if not path.is_relative_to(root) or str(path) != name or ".." in path.parts:
            raise FinThesisError(f"Required raw lineage is unavailable for {path}.")
        references[str(path.relative_to(root))] = name
    cur = await c.execute(
        """SELECT l.relative_path,l.id,l.sha256,l.bytes_written FROM json_each(?) request
        CROSS JOIN historical_local_archives l ON l.relative_path=request.value AND l.storage_root_key=?
        WHERE l.status='complete' AND (l.external_archive_id IS NULL OR EXISTS (
            SELECT 1 FROM historical_raw_interpretations i
            WHERE i.sha256=l.sha256
            AND i.import_provenance->>'$.binding.readiness.normalization_handoff'='ready'
            AND (i.id=l.external_archive_id OR EXISTS (
                SELECT 1 FROM historical_raw_bindings b
                WHERE b.local_archive_id=l.id AND b.interpretation_id=i.id
            ))
        ))""",
        (list(references), root_key(root)),
    )
    links: dict[str, tuple[int, str]] = {}
    for path, ident, digest, size in await cur.fetchall():
        name = references[path]
        if "raw_size" in evidence and evidence["raw_size"].get(name) != size:
            raise FinThesisError(f"Raw archive size differs from the registry for {name}.")
        links[name] = (ident, digest)
    if "expected_archive_ids" in evidence and evidence["expected_archive_ids"] != {
        name: link[0] for name, link in links.items()
    }:
        raise FinThesisError("Raw archive identity differs from the submitted selection.")
    for name, digest in wanted.items():
        if name not in links or (digest is not None and links[name][1] != digest):
            raise FinThesisError(f"Required raw lineage is ambiguous or changed for {name}.")
    return links


def primary_reference(source: Path) -> tuple[Path, str | None]:
    if source.is_symlink():
        raise FinThesisError("A publication reference must not be a symlink.")
    if not source.is_file() or source.name == "manifest.json":
        return source, None
    absolute = source.absolute()
    if absolute.resolve() != absolute:
        raise FinThesisError("A primary file reference must be canonical.")
    for root in absolute.parents:
        if (root / "manifest.json").is_file():
            return root, absolute.relative_to(root).as_posix()
    raise FinThesisError("No owning publication manifest found for the selected file.")


async def pin_raw_inputs(
    paths: ProjectPaths,
    jobs: list[dict[str, Any]],
    *,
    expected: dict[str, tuple[int, str]] | None = None,
) -> tuple[dict[str, dict[str, str]], dict[str, int]]:
    """Bind immutable registry identities. Only the Engine reads the selected bytes."""
    root = paths.raw_dir.resolve()
    inputs: dict[str, set[str]] = {}
    requested: dict[str, str | None] = {}
    try:
        for job in jobs:
            names: set[str] = set()
            for task in job["tasks"]:
                path = paths.root / task["input_path"]
                if not path.is_relative_to(root) or path.resolve() != path or not path.is_file():
                    raise FinThesisError(f"Required managed raw input is unavailable: {path}")
                name = str(path)
                requested[name] = expected[name][1] if expected and name in expected else None
                names.add(name)
            inputs[str(job["job_id"])] = names
        async with database_connection(database_dsn(paths.root)) as c, c.transaction(readonly=True):
            links = await raw_link_map(c, paths, {"raw_sha256": requested})
        if links.keys() != requested.keys() or (expected is not None and links != expected):
            raise ArchiveSelectionError(
                "Submitted jobs differ from the exact acquired archive selection."
            )
    except FinThesisError as error:
        if expected is not None:
            raise ArchiveSelectionError(str(error)) from error
        raise
    return (
        {key: {name: links[name][1] for name in sorted(names)} for key, names in inputs.items()},
        {name: ident for name, (ident, _) in links.items()},
    )


async def dataset_inputs(c: AsyncConnection[TupleRow], evidence: dict[str, Any]) -> list[int]:
    """Bind the submitted merge selection to active normalized registry file IDs."""
    inputs = evidence["merge_inputs"]
    ids = [item["database_id"] for item in inputs]
    cur = await c.execute(
        """SELECT d.id,p.storage_root,p.instrument_namespace,p.engine_dataset_id,
                  p.evidence->>'manifest_sha256',d.primary_file,d.file_sha256
            FROM historical_datasets d
            JOIN historical_dataset_publications p ON p.id=d.publication_id
            WHERE d.operation='normalize' AND d.status='complete'
              AND d.id IN (SELECT value FROM json_each(?))""",
        (ids,),
    )
    records = {row[0]: row[1:] for row in await cur.fetchall()}
    for item in inputs:
        if records.get(item["database_id"]) != (
            item["path"],
            item["namespace"],
            str(item["engine_id"]),
            item["manifest_sha256"],
            item["primary_file"],
            item["file_sha256"],
        ):
            raise FinThesisError(f"Required normalized lineage is unavailable for {item['path']}.")
    return ids


async def _prepare(
    paths: ProjectPaths,
    c: AsyncConnection[TupleRow],
    ordered: list[dict[str, Any]],
    execution: dict[str, Any] | None,
) -> list[Publication]:
    publications: list[Publication] = []
    for evidence in ordered:
        if evidence["operation"] == "normalize":
            hashes = evidence["raw_sha256"]
            if not hashes or hashes != evidence.get("expected_raw_sha256", hashes):
                raise FinThesisError("Raw archives changed since the request was submitted.")
            links = await raw_link_map(c, paths, evidence)
            evidence["raw_links_by_path"] = links
            raw = set(links.values())
            parents = []
        elif evidence["operation"] == "merge":
            raw = set[tuple[int, str]]()
            parents = await dataset_inputs(c, evidence)
        else:
            raise FinThesisError("Unsupported Engine registration operation.")
        publications.append(
            prepare_publication(evidence, execution=execution, raw=raw, parents=parents)
        )
    return publications


async def _persist(
    c: AsyncConnection[TupleRow], plans: list[Publication], clock: Timings, receipt: dict[str, Any]
) -> None:
    publications: dict[str, dict[str, Any]] = {}
    receipt["transaction"] = "not_started"
    start = perf_counter_ns()
    try:
        # Never dispatch callbacks, access the filesystem or wait on an Engine under the writer.
        clock.phase = "sqlite_writer_wait"
        async with c.transaction():
            clock.durations[clock.phase] = (perf_counter_ns() - start) / 1e6
            receipt["transaction"] = "active"
            for item in plans:
                publications[item.root] = await register_files(c, item, timings=clock)
            clock.phase = "transaction_commit"
            start = perf_counter_ns()
        receipt["transaction"] = "committed"
    finally:
        if clock.phase in ("sqlite_writer_wait", "transaction_commit"):
            clock.durations[clock.phase] = (perf_counter_ns() - start) / 1e6
        if receipt["transaction"] == "active":
            # A cancelled await can race a successful SQLite COMMIT.
            receipt["transaction"] = (
                "uncertain" if clock.phase == "transaction_commit" else "rolled_back"
            )
    database_ids = {
        path: ident for p in publications.values() for path, ident in p["files"].items()
    }
    file_states = {
        path: state for p in publications.values() for path, state in p["file_states"].items()
    }
    receipt.update(
        registration="registered",
        catalogue_dataset_ids=database_ids,
        publications=publications,
        file_states=file_states,
        counts={
            "publications": len(publications),
            "primary_files": len(database_ids),
            "new": list(file_states.values()).count("new"),
            "reused": list(file_states.values()).count("reused"),
        },
    )
    if len(database_ids) == 1:
        receipt["catalogue_dataset_id"] = next(iter(database_ids.values()))


async def register_verified(
    paths: ProjectPaths,
    verified: list[dict[str, Any]],
    *,
    receipt_directory: Path,
    execution: dict[str, Any] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Persist verified metadata. Recovery checks identities even after a lost COMMIT reply."""
    started = perf_counter_ns()
    if any(
        not all(
            isinstance(item.get(k), str) and item[k]
            for k in ("path", "instrument_namespace", "engine_dataset_id")
        )
        for item in verified
    ):
        raise FinThesisError("Missing Engine publication identity.")
    ordered = sorted(
        (dict(e) for e in verified),
        key=lambda e: (e["instrument_namespace"], e["engine_dataset_id"]),
    )
    if not ordered or len({e["path"] for e in ordered}) != len(ordered):
        raise FinThesisError("Expected distinct verified publications.")
    clock = Timings({})
    destination = receipt_directory / "registration-result.json"
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "environment": database_purpose(),
        "publication": "committed",
        "registration": "pending",
        "registration_phase": "preparing",
        "transaction": "not_started",
        "registration_timings_ms": clock.durations,
        "evidence": ordered,
        "execution": execution,
        "registration_receipt": str(destination),
    }

    def announce(phase: str) -> None:
        receipt["registration_phase"] = phase
        if progress is not None:
            progress(phase)

    with clock.measure("intent_persistence"):
        await disk(write_job, receipt_directory / "registration-intent.json", receipt)
    interrupted = False
    try:
        announce("registry_identity")
        clock.phase = "registry_identity"
        start = perf_counter_ns()
        async with database_connection(database_dsn(paths.root)) as c:
            identity = await registry_id(c)
            if execution is not None:
                require_registry(execution, identity)
            receipt["registry_id"] = identity
            clock.durations["registry_identity"] = (perf_counter_ns() - start) / 1e6
            announce("metadata_preparation")
            with clock.measure("metadata_preparation"):
                plans = await _prepare(paths, c, ordered, execution)
            announce("sqlite_writer_wait")
            await _persist(c, plans, clock, receipt)
    except asyncio.CancelledError:
        interrupted = True
        receipt.update(
            registration="interrupted",
            error="Registration interrupted. Recover from the execution intent.",
        )
    except (FinThesisError, OSError, ValueError, KeyError, TypeError) as error:
        receipt["registration"] = "pending" if isinstance(error, DatabaseError) else "failed"
        receipt["error"] = str(error)
        if isinstance(error, DatabaseError) and clock.phase == "sqlite_writer_wait":
            receipt["error"] = (
                "SQLite writer unavailable. Check other writers before recovering registration."
            )
    failed_at = clock.phase
    if not interrupted:
        announce("receipt_persistence")
    receipt["registration_phase"] = (
        "complete" if receipt["registration"] == "registered" else failed_at
    )
    receipt["receipt_persisted"] = True
    try:
        # The duration of this final fsync is only known to the parent execution report.
        with clock.measure("receipt_persistence"):
            await disk(write_job, destination, receipt)
    except (OSError, ValueError) as error:
        receipt.update(
            registration="pending",
            registration_phase="receipt_persistence",
            receipt_persisted=False,
            error=f"Could not persist registration receipt. Recover the execution intent: {error}",
        )
    clock.durations["total"] = (perf_counter_ns() - started) / 1e6
    if interrupted:
        raise asyncio.CancelledError
    if receipt["registration"] == "registered":
        announce("complete")
    return receipt


async def register(
    paths: ProjectPaths, source: Path, *, lifecycle: Callable[[str], None] = lambda _: None
) -> dict[str, Any]:
    try:
        lifecycle("verify")
        root, selected = await disk(primary_reference, source)
        evidence = await disk(verify, paths, root, raw=True)
        if selected is not None:
            evidence["selected_primary"] = selected
    except (ValueError, KeyError, TypeError) as error:
        raise FinThesisError(f"Invalid normalization output evidence: {error}") from error
    lifecycle("register")
    return await register_verified(
        paths,
        [evidence],
        receipt_directory=paths.runs_dir / f"dataset-register-{uuid4().hex}",
        progress=lambda phase: lifecycle(f"register.{phase}"),
    )
