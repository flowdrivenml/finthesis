"""Select committed registry inputs and submit exactly one Rust MergeJob."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shlex
import shutil
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Self, cast
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from forge.historical.engine.managed import checksum, resolve, supervised
from forge.historical.engine.process import (
    Lifecycle,
    PreparationObserver,
    check,
    ignore_preparation,
    joined_io,
    supervise,
)
from forge.historical.engine.work import READY_MESSAGE, WorkIndex, merge_key, output_present
from forge.historical.merge.config import (
    DatabaseID,
    DerivedRecipe,
    StreamRank,
    TimelineOrdering,
    Timestamp,
    normalization_source,
)
from forge.historical.merge.discovery import discover
from forge.historical.merge.evidence import bind_job, registration_evidence
from forge.historical.merge.evidence import validate as validate_publication
from forge.historical.normalization.datasets import (
    primary_reference,
    register_verified,
    verify,
)
from forge.historical.normalization.execution import persist_outputs, run_process, sync_submission
from forge.historical.normalization.service import write_job
from forge.orchestration.registry import inherit_recipe, recipe_evidence, retain_recipe
from forge.shared import compatibility
from forge.shared.config.loader import configuration_errors
from forge.shared.config.models import SettingsModel
from forge.shared.config.toml import dumps
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    database_flag,
    database_purpose,
    is_testing,
    pinned_registry,
    require_registry,
    selected_registry_id,
)
from forge.shared.errors import FinThesisError
from forge.shared.identity import RunOperation
from forge.shared.paths import ProjectPaths

TEMPLATE = (
    "# Example registry primary-file IDs in precedence order. Replace before preparing.\n"
    + dumps(
        {
            "dataset_ids": [1, 2],
            "start_ns": 1727683200000000000,
            "end_ns": 1727769600000000000,
        }
    )
)


class Recipe(SettingsModel, frozen=True):
    dataset_ids: list[DatabaseID] = Field(min_length=1)
    registry_id: Annotated[UUID, Field(strict=False)] | None = None
    publication_ids: list[DatabaseID] | None = Field(default=None, min_length=1)
    selection_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    file_subset: bool = False
    start_ns: Timestamp
    end_ns: Timestamp
    stream_ranks: dict[str, StreamRank] = Field(default_factory=dict)
    timeline_ordering: TimelineOrdering | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if len(set(self.dataset_ids)) != len(self.dataset_ids):
            raise ValueError("Select each registered dataset once.")
        if self.publication_ids is not None and (
            self.registry_id is None
            or self.selection_sha256 is None
            or len(set(self.publication_ids)) != len(self.publication_ids)
        ):
            raise ValueError("Select unique publications from a verified registry.")
        if self.file_subset and self.publication_ids is None:
            raise ValueError("An exact file subset requires its registry publications.")
        if self.start_ns >= self.end_ns:
            raise ValueError("Merge range must satisfy start_ns < end_ns.")
        return self


def read_json(path: Path) -> dict[str, Any]:
    try:
        result = json.loads(path.read_bytes())
    except ValueError as error:
        raise FinThesisError(f"Invalid JSON artifact {path}: {error}") from error
    if not isinstance(result, dict):
        raise FinThesisError(f"Expected a JSON object in {path}.")
    return cast(dict[str, Any], result)


def file_pins(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "dataset_id": item["database_id"],
        "path": item["registered_path"],
        "sha256": item["file_sha256"],
        "publication": {
            "engine_dataset_id": str(item["engine_id"]),
            "manifest_path": item["manifest_path"],
            "manifest_sha256": item["manifest_sha256"],
        },
    }


def file_input(item: dict[str, Any]) -> dict[str, Any]:
    return {
        **file_pins(item),
        "stream_id": item["stream_id"],
        "stream_rank": item["stream_rank"],
        "content_type": item["content_type"],
    }


async def select_inputs(
    paths: ProjectPaths,
    *,
    ids: list[int] | None = None,
    publication_ids: list[int] | None = None,
    expected_publications: list[int] | None = None,
    include_publication_ids: bool = False,
    job: dict[str, Any] | None = None,
    recovery: bool = False,
    engine_admission: bool = False,
) -> list[dict[str, Any]]:
    references: list[tuple[int, str, dict[str, Any]]] = []
    submitted_files: list[dict[str, Any]] | None = None
    if ids is None and publication_ids is None:
        if job and job.get("primary_files"):
            # Keep registration recovery for publications produced with the previous contract.
            references = [
                (engine, job["input_paths"][str(engine)], item)
                for engine in job["inputs"]
                for item in job["primary_files"][str(engine)]
            ]
        elif (
            job
            and isinstance(job.get("inputs"), list)
            and all(isinstance(item, dict) for item in job["inputs"])
        ):
            submitted_files = job["inputs"]
            assert submitted_files is not None
            candidates = [item.get("dataset_id") for item in submitted_files]
            if any(type(identity) is not int for identity in candidates):
                raise FinThesisError("Merge input requires a registered file dataset ID.")
            ids = [identity for identity in candidates if isinstance(identity, int)]
        else:
            raise FinThesisError("Prepare a new merge from registered file dataset IDs.")
    if ids is not None and (
        not ids
        or any(type(i) is not int or not 0 < i < 2**63 for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise FinThesisError("Select valid registered file dataset IDs without duplicates.")

    async with database_connection(database_dsn(paths.root)) as c:
        query = """SELECT d.id,d.storage_path,d.primary_file,d.file_sha256,d.operation_details,
                   d.start_timestamp_ns,d.end_timestamp_ns,p.storage_root,p.engine_dataset_id,
                   p.instrument_namespace,p.evidence->>'manifest_sha256',p.manifest_path,p.id
                   FROM historical_datasets d JOIN historical_dataset_publications p ON p.id=d.publication_id
                   WHERE d.operation='normalize' AND p.operation='normalize' AND d.status='complete'
                   AND d.storage_format='parquet' AND d.primary_file IS NOT NULL"""
        rows: list[tuple[Any, ...]]
        eligible = """ AND NOT EXISTS (
            SELECT 1 FROM historical_publication_invalidations i WHERE i.publication_id=p.id
        ) AND NOT EXISTS (
            SELECT 1 FROM historical_publication_supersessions s
            WHERE s.publication_id=p.id AND s.state <> 'retained'
        )"""
        if publication_ids is not None:
            if not publication_ids or len(set(publication_ids)) != len(publication_ids):
                raise FinThesisError("Select each normalized registry publication once.")
            cur = await c.execute(
                query
                + eligible
                + " AND p.id IN (SELECT value FROM json_each(?)) ORDER BY (SELECT key FROM json_each(?) WHERE value=p.id),d.id",
                (publication_ids, publication_ids),
            )
            rows = list(await cur.fetchall())
            missing = set(publication_ids) - {row[12] for row in rows}
            if missing:
                raise FinThesisError(
                    f"No eligible normalized primary files for publications {sorted(missing)}."
                )
        elif ids is not None:
            cur = await c.execute(
                query
                + " AND d.id IN (SELECT value FROM json_each(?))"
                + (eligible if expected_publications is not None else ""),
                (ids,),
            )
            records = {r[0]: r for r in await cur.fetchall()}
            if set(records) != set(ids):
                raise FinThesisError(
                    f"Select active normalized file dataset IDs. Unavailable: {sorted(set(ids) - records.keys())}."
                )
            rows = [records[i] for i in ids]
        else:
            rows = []
            for engine, root, item in references:
                cur = await c.execute(
                    query + " AND p.storage_root=? AND d.primary_file=? AND d.file_sha256=?",
                    (root, item["path"], item["sha256"]),
                )
                found = await cur.fetchall()
                if len(found) != 1 or found[0][8] != str(engine):
                    raise FinThesisError(
                        f"No unique registered file matches {root}/{item['path']}."
                    )
                rows.append(found[0])

        # Pull one retained Engine envelope per publication. The registered
        # input resolver checks these exact pins during validation/execution.
        publications: dict[str, dict[str, Any]] = {}
        if engine_admission:
            cur = await c.execute(
                """SELECT storage_root,evidence FROM historical_dataset_publications
                WHERE id IN (SELECT value FROM json_each(?))""",
                (sorted({row[12] for row in rows}),),
            )
            publications = {
                root: value
                for root, value in await cur.fetchall()
                if value.get("registration_version") == 1 and value.get("verified") is True
            }

    if expected_publications is not None and {row[12] for row in rows} != set(
        expected_publications
    ):
        raise FinThesisError("The prepared merge no longer selects the reviewed publication IDs.")

    result: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, dict[str, Any]]] = {}
    by_engine: dict[str, str] = {}
    file_ids: dict[tuple[int, int], int] = {}
    selections: dict[str, set[str]] = {}
    for row in rows:
        selections.setdefault(row[7], set()).add(row[2])
    declarations = {item["dataset_id"]: item for item in submitted_files or []}
    for (
        db_id,
        file,
        relative,
        sha,
        summary,
        start,
        end,
        root,
        engine,
        namespace,
        manifest_sha,
        manifest_path,
        publication_id,
    ) in rows:
        if not all((file, relative, root, engine, namespace, sha, manifest_sha, manifest_path)):
            raise FinThesisError(
                f"Dataset {db_id} lacks a registered file path, publication identity or fingerprint."
            )
        if not Path(file).is_absolute() or not Path(manifest_path).is_absolute():
            raise FinThesisError(
                f"Dataset {db_id} requires absolute registered file and manifest paths."
            )
        if engine in by_engine and by_engine[engine] != root:
            raise FinThesisError(f"Ambiguous engine publication ID {engine}.")
        by_engine[engine] = root
        if root not in publications:
            publications[root] = await asyncio.to_thread(
                verify, paths, Path(root), selected_files=selections[root]
            )
        evidence = publications[root]
        manifest = evidence["manifest"]
        if (
            evidence["manifest_sha256"] != manifest_sha
            or evidence["instrument_namespace"] != namespace
            or str(manifest["dataset_id"]) != engine
            or evidence["manifest_path"] != manifest_path
            or file != str(Path(root) / relative)
            or evidence["inventory_sha256"].get(relative) != sha
        ):
            raise FinThesisError(
                f"Selected dataset {db_id} disagrees with its publication or primary checksum."
            )
        if root not in summaries:
            summaries[root] = {f["path"]: f for f in evidence["file_summaries"]}
        entry = summaries[root].get(relative)
        if entry is None or (start, end) != (
            entry["start_timestamp_ns"],
            entry["end_timestamp_ns"],
        ):
            raise FinThesisError(f"Dataset {db_id} is not an exact primary manifest member.")
        if "physical_identity" in entry:
            device, inode = entry["physical_identity"]
            physical_file = (device, inode)
            if physical_file in file_ids:
                raise FinThesisError(
                    f"Datasets {file_ids[physical_file]} and {db_id} reference the same physical file: {file}"
                )
            file_ids[physical_file] = db_id
        owners = {member["stream_id"] for member in entry["memberships"]}
        if len(owners) != 1:
            raise FinThesisError(f"Dataset {db_id} has no unique committed stream owner.")
        result.append(
            {
                "stream_id": owners.pop(),
                "content_type": manifest["content_type"],
                "database_id": db_id,
                "engine_id": int(engine),
                **(
                    {"registry_publication_id": publication_id}
                    if publication_ids is not None or include_publication_ids
                    else {}
                ),
                "namespace": namespace,
                "path": root,
                "primary_file": relative,
                "registered_path": file,
                "manifest_path": manifest_path,
                "file_sha256": sha,
                "manifest_sha256": manifest_sha,
                "start_ns": start,
                "end_ns": end,
                "integrity_status": manifest["integrity_status"],
                "requires_causal_timeline": (
                    manifest["content_type"] == "depth" and manifest["protocol_version"] >= 4
                ),
                "memberships": summary["memberships"],
            }
        )
    if references and any(
        item["manifest_sha256"] != expected["manifest_sha256"]
        for item, (_, _, expected) in zip(result, references, strict=True)
    ):
        raise FinThesisError("Submitted file selection has stale publication fingerprints.")
    if submitted_files is not None:
        fields = {"stream_id", "stream_rank", "content_type"}
        legacy = recovery and all(not fields.intersection(item) for item in submitted_files)
        expected_files: list[dict[str, Any]] = []
        for item in result:
            if legacy:
                expected_files.append(file_pins(item))
            else:
                declaration = declarations[item["database_id"]]
                rank = declaration.get("stream_rank")
                if type(rank) is not int or not 0 <= rank < 2**32:
                    raise FinThesisError(
                        "Invalid or missing stream rank. Regenerate the merge job."
                    )
                item["stream_rank"] = rank
                expected_files.append(file_input(item))
        if expected_files != submitted_files:
            raise FinThesisError(
                "Submitted file inputs disagree with registered paths or fingerprints."
            )
    if len({item["namespace"] for item in result}) != 1:
        raise FinThesisError("Select files from a single instrument namespace.")
    return result


async def publication_recipe(
    paths: ProjectPaths,
    publication_ids: list[int],
    *,
    dataset_ids: list[int] | None = None,
    start_ns: int | None = None,
    end_ns: int | None = None,
    stream_ranks: dict[str, int] | None = None,
    timeline_ordering: str | None = None,
) -> tuple[Recipe, dict[str, Any]]:
    """Pin verified primary files from whole publications or an explicit file subset."""
    registry = await selected_registry_id(paths.root)
    with pinned_registry(registry):
        selected = (
            await select_inputs(paths, publication_ids=publication_ids)
            if dataset_ids is None
            else await select_inputs(
                paths,
                ids=dataset_ids,
                expected_publications=publication_ids,
                include_publication_ids=True,
            )
        )
    recipe = Recipe.model_validate(
        {
            "dataset_ids": [item["database_id"] for item in selected],
            "registry_id": registry,
            "publication_ids": publication_ids,
            "selection_sha256": publication_selection_sha256(selected),
            **({"file_subset": True} if dataset_ids is not None else {}),
            "start_ns": start_ns
            if start_ns is not None
            else min(item["start_ns"] for item in selected),
            "end_ns": end_ns
            if end_ns is not None
            else max(item["end_ns"] for item in selected) + 1,
            "stream_ranks": stream_ranks or {},
            "timeline_ordering": timeline_ordering,
        }
    )
    return recipe, describe_publication_selection(recipe, selected)


def publication_selection_sha256(selected: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest()


def describe_publication_selection(
    recipe: Recipe, selected: list[dict[str, Any]]
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in selected:
        groups.setdefault(item["stream_id"], []).append(item)
    for stream, files in groups.items():
        observed = sorted(files, key=lambda item: item["start_ns"])
        latest = observed[0]
        for item in observed[1:]:
            if item["start_ns"] <= latest["end_ns"] and (
                item["registry_publication_id"] != latest["registry_publication_id"]
            ):
                raise FinThesisError(
                    f"Overlapping registry publications for {stream}: "
                    f"{latest['registry_publication_id']} and {item['registry_publication_id']}. "
                    "Select the intended generation explicitly."
                )
            if item["end_ns"] > latest["end_ns"]:
                latest = item
    return {
        "registry_id": str(recipe.registry_id),
        "inputs": selected,
        "streams": assign_ranks(selected, recipe.stream_ranks, {}),
        "coverage": coverage(selected, recipe.start_ns, recipe.end_ns),
    }


def publication_selection(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_engine: dict[int, dict[str, Any]] = {}
    for item in selected:
        identity = item["engine_id"]
        by_engine.setdefault(identity, item)
    return list(by_engine.values())


def coverage(inputs: list[dict[str, Any]], start_ns: int, end_ns: int) -> dict[str, Any]:
    start, end = start_ns, end_ns
    observations: dict[str, list[tuple[int, int]]] = {}
    envelopes: dict[str, set[tuple[int, int]]] = {}
    for item in inputs:
        lo, hi = max(start, item["start_ns"]), min(end, item["end_ns"] + 1)
        if lo >= hi:
            raise FinThesisError(
                f"Registry input {item['database_id']} does not overlap the merge interval."
            )
        for member in item["memberships"]:
            first = member.get("start_timestamp_ns", item["start_ns"])
            last = member.get("end_timestamp_ns", item["end_ns"])
            left, right = max(start, first), min(end, last + 1)
            if left < right:
                stream = member["stream_id"]
                observations.setdefault(stream, []).append((left, right))
                envelopes.setdefault(stream, set()).add((first, last))
    gaps: dict[str, list[tuple[int, int]]] = {}
    for stream, intervals in sorted(observations.items()):
        cursor = start
        missing: list[tuple[int, int]] = []
        for left, right in sorted(intervals):
            if left > cursor:
                missing.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < end:
            missing.append((cursor, end))
        if missing:
            gaps[stream] = missing
    return {
        "requested": {"start_ns": start, "end_ns": end},
        "observed_extent_gaps": gaps,
        "observed_intervals_inclusive": {
            stream: sorted(extents) for stream, extents in sorted(envelopes.items())
        },
        "files_extending_outside": sorted(
            {
                item["database_id"]
                for item in inputs
                if item["start_ns"] < start or item["end_ns"] >= end
            }
        ),
        "continuity": "unresolved",
        "note": "Observed timestamp bounds cannot prove continuous source coverage.",
    }


def registered_inputs(paths: ProjectPaths, binary: Path) -> bool:
    """Pre-v1 pinned mergers rely on a separate Rust normalizer preflight."""
    response = supervised([str(binary), "--help"], cwd=paths.root)
    return response.returncode == 0 and "--registered-inputs" in response.stdout


def validation_command(
    paths: ProjectPaths, binary: Path, source: Path, config: Path | None
) -> list[str]:
    return [
        str(binary),
        "--validate-job",
        str(source),
        *(["--registered-inputs"] if registered_inputs(paths, binary) else []),
        "--project-root",
        str(paths.root),
        "--config",
        str(config or runtime_path(paths)),
    ]


def validate_job(
    paths: ProjectPaths, binary: Path, source: Path, config: Path | None = None
) -> None:
    response = supervised(validation_command(paths, binary, source, config), cwd=paths.root)
    if response.returncode:
        raise FinThesisError(f"Production merge validation failed: {response.stdout}")


async def validate_async(
    paths: ProjectPaths, binary: Path, source: Path, config: Path, directory: Path
) -> None:
    response = await check(
        validation_command(paths, binary, source, config), paths.root, directory, "validation"
    )
    if response.returncode:
        raise FinThesisError(f"Production merge validation failed: {response.stdout}")


def source_selection(paths: ProjectPaths, recipe: DerivedRecipe) -> dict[str, Any]:
    return asyncio.run(source_selection_async(paths, recipe))


async def source_selection_async(paths: ProjectPaths, recipe: DerivedRecipe) -> dict[str, Any]:
    path, config, fingerprint = await joined_io(
        normalization_source, paths, recipe.selection.source
    )
    result = await discover(paths, recipe, path, config)
    selected = set(result["selected_dataset_ids"])
    result["coverage"] = coverage(
        [
            {
                "database_id": item["database_id"],
                "start_ns": item["start_ns"],
                "end_ns": item["end_ns"],
                "memberships": [
                    member for member in item["memberships"] if member["request_indexes"]
                ],
            }
            for item in result["candidates"]
            if item["database_id"] in selected
        ],
        recipe.start_ns,
        recipe.end_ns,
    )
    result["coverage"]["missing_request_indexes"] = [
        item["request_index"] for item in result["missing"]
    ]
    result["interval_display"] = (
        f"{recipe.interval.start.astimezone(UTC).isoformat()} → {recipe.interval.end.astimezone(UTC).isoformat()}"
    )
    result["source"] = {
        "reference": recipe.selection.source,
        "path": str(path),
        "sha256": fingerprint,
    }
    return result


def prepare(
    paths: ProjectPaths, recipe: Recipe | DerivedRecipe, name: str, *, dry_run: bool = False
) -> dict[str, Any]:
    identity = uuid4().int & (2**63 - 1)
    directory = paths.runs_dir / f"merge-prepare-{identity}"
    result: dict[str, Any] = {}
    if isinstance(recipe, DerivedRecipe):
        result = source_selection(paths, recipe)
        result.update(
            recipe=name,
            environment=database_purpose(),
            report_path=str(directory / "prepare-report.json"),
        )
        if result["blockers"]:
            return blocked(directory, result, dry_run=dry_run)
        ids = result["selected_dataset_ids"]
    else:
        ids = recipe.dataset_ids
    try:
        return prepare_job(paths, recipe, name, identity, directory, ids, result, dry_run=dry_run)
    except (FinThesisError, OSError, ValueError) as error:
        if not isinstance(recipe, DerivedRecipe) and not dry_run:
            raise
        result.update(recipe=name, environment=database_purpose())
        result.setdefault("blockers", []).append(
            {
                "dataset_ids": ids,
                "reason": str(error),
                "suggestion": "Check the selected publications and narrow or correct the recipe before preparing again.",
            }
        )
        return blocked(directory, result, dry_run=dry_run)


def blocked(directory: Path, report: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
    report.update(status="blocked", compatibility="blocked")
    if dry_run:
        report["dry_run"] = True
        return report
    directory.mkdir(parents=True, exist_ok=True)
    write_job(directory / "prepare-report.json", report)
    return report


def load_recipe(source: Path, *, retain: bool = True) -> Recipe | DerivedRecipe:
    with configuration_errors(source):
        data = source.read_bytes()
        document = tomllib.loads(data.decode())
        recipe = (
            DerivedRecipe.model_validate(document)
            if {"version", "interval", "selection"} & document.keys()
            else Recipe.model_validate(document)
        )
    if retain:
        retain_recipe(
            RunOperation.MERGE,
            source,
            data,
            effective=recipe.model_dump(mode="json"),
            family="merge",
        )
    return recipe


def validate_recipe(paths: ProjectPaths, recipe: Recipe | DerivedRecipe) -> None:
    if isinstance(recipe, DerivedRecipe):
        normalization_source(paths, recipe.selection.source)


def verify_recipe_registry(recipe: Recipe | DerivedRecipe, registry: str) -> None:
    if isinstance(recipe, Recipe) and recipe.registry_id is not None:
        require_registry({"registry_id": str(recipe.registry_id)}, registry)


async def reviewed_inputs(
    paths: ProjectPaths,
    recipe: Recipe | DerivedRecipe,
    ids: list[int],
    registry: str,
    *,
    include_publication_ids: bool = False,
    engine_admission: bool = False,
) -> list[dict[str, Any]]:
    verify_recipe_registry(recipe, registry)
    with pinned_registry(registry):
        if isinstance(recipe, Recipe) and recipe.publication_ids is not None:
            selected = (
                await select_inputs(
                    paths,
                    ids=ids,
                    engine_admission=engine_admission,
                    expected_publications=recipe.publication_ids,
                    include_publication_ids=True,
                )
                if recipe.file_subset
                else await select_inputs(
                    paths, publication_ids=recipe.publication_ids, engine_admission=engine_admission
                )
            )
            if [item["database_id"] for item in selected] != ids or publication_selection_sha256(
                selected
            ) != recipe.selection_sha256:
                raise FinThesisError("The selected publication membership or evidence has changed.")
            describe_publication_selection(recipe, selected)
            if include_publication_ids:
                return selected
            return [
                {key: value for key, value in item.items() if key != "registry_publication_id"}
                for item in selected
            ]
        return await select_inputs(paths, ids=ids, engine_admission=engine_admission)


def runtime_path(paths: ProjectPaths) -> Path:
    return paths.runtime_config("merge")


def assign_ranks(
    selected: list[dict[str, Any]],
    overrides: dict[str, int],
    candidates: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in selected:
        groups.setdefault(item["stream_id"], []).append(item)
    if overrides.keys() - groups.keys() or len(set(overrides.values())) != len(overrides):
        raise FinThesisError("Rank overrides must refer to selected streams and use unique ranks.")

    def requested(stream: str) -> tuple[int, str]:
        return (
            min(
                (
                    index
                    for item in groups[stream]
                    for member in candidates[item["database_id"]]["memberships"]
                    if member["stream_id"] == stream
                    for index in member["request_indexes"]
                ),
                default=2**63,
            ),
            stream,
        )

    order = sorted(groups, key=requested) if candidates else groups
    reserved = set(overrides.values())
    available = (rank for rank in range(2**32) if rank not in reserved)
    summary: list[dict[str, Any]] = []
    for stream in order:
        files = groups[stream]
        if len({item["content_type"] for item in files}) != 1:
            raise FinThesisError(f"Conflicting content types for stream {stream}.")
        rank = overrides[stream] if stream in overrides else next(available)
        for item in files:
            item["stream_rank"] = rank
        summary.append(
            {
                "stream_id": stream,
                "stream_rank": rank,
                "content_type": files[0]["content_type"],
                "file_count": len(files),
            }
        )
    return sorted(summary, key=lambda stream: stream["stream_rank"])


def effective_runtime(paths: ProjectPaths, binary: Path, config: Path) -> dict[str, Any]:
    result = supervised([str(binary), "--runtime-settings", str(config)], cwd=paths.root)
    if result.returncode:
        raise FinThesisError(f"Could not resolve merge runtime: {result.stdout}")
    settings: object = json.loads(result.stdout)
    if not isinstance(settings, dict):
        raise FinThesisError("Expected merge runtime settings from the engine.")
    return cast(dict[str, Any], settings)


def prepare_job(
    paths: ProjectPaths,
    recipe: Recipe | DerivedRecipe,
    name: str,
    identity: int,
    directory: Path,
    ids: list[int],
    discovery: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    async def select() -> tuple[str, list[dict[str, Any]]]:
        registry = await selected_registry_id(paths.root)
        return registry, await reviewed_inputs(paths, recipe, ids, registry)

    registry, selected = asyncio.run(select())
    return assemble_job(
        paths,
        recipe,
        name,
        identity,
        directory,
        selected,
        discovery,
        registry=registry,
        dry_run=dry_run,
    )


async def prepare_direct(
    paths: ProjectPaths,
    recipe: Recipe,
    name: str,
    *,
    historical: Path,
    executable: Path,
    lifecycle: Lifecycle = lambda _: None,
    on_candidate: PreparationObserver = ignore_preparation,
) -> dict[str, Any]:
    return await prepare_async(
        paths,
        recipe,
        name,
        historical=historical,
        executable=executable,
        lifecycle=lifecycle,
        on_candidate=on_candidate,
    )


async def prepare_async(
    paths: ProjectPaths,
    recipe: Recipe | DerivedRecipe,
    name: str,
    *,
    historical: Path | None = None,
    executable: Path | None = None,
    lifecycle: Lifecycle = lambda _: None,
    on_candidate: PreparationObserver = ignore_preparation,
) -> dict[str, Any]:
    identity = uuid4().int & (2**63 - 1)
    directory = paths.runs_dir / f"merge-prepare-{identity}"
    discovery: dict[str, Any] = {}
    if isinstance(recipe, DerivedRecipe):
        discovery = await source_selection_async(paths, recipe)
        discovery.update(recipe=name, report_path=str(directory / "prepare-report.json"))
        if discovery["blockers"]:
            return await joined_io(blocked, directory, discovery)
        ids = discovery["selected_dataset_ids"]
    else:
        ids = recipe.dataset_ids
    registry = await selected_registry_id(paths.root)
    binary = executable or await joined_io(resolve, paths, "merge")
    selected = await reviewed_inputs(
        paths,
        recipe,
        ids,
        registry,
        engine_admission=await joined_io(registered_inputs, paths, binary),
    )
    result = await joined_io(
        lambda: assemble_job(
            paths,
            recipe,
            name,
            identity,
            directory,
            selected,
            discovery,
            registry=registry,
            validate=False,
            preview_work=historical is None and executable is None,
        )
    )
    if result["status"] == "complete":
        return result
    source = Path(result["job_path"])
    runtime = paths.runtime_config("merge", historical)
    config = directory / runtime.name
    result["candidate_executable_sha256"] = await joined_io(
        copy_runtime, result, binary, runtime, config
    )
    candidate = directory / "prepare-candidate.json"
    write_job(candidate, result)
    on_candidate(source, candidate)
    return await validate_candidate(paths, source, result, binary, lifecycle=lifecycle)


async def validate_candidate(
    paths: ProjectPaths,
    source: Path,
    result: dict[str, Any],
    executable: Path,
    *,
    lifecycle: Lifecycle,
) -> dict[str, Any]:
    root = source.parent
    config = root / str(result.get("configuration_filename", "general.toml"))
    digest = result["candidate_executable_sha256"]
    if (
        checksum(executable) != digest
        or checksum(config) != result["configuration_sha256"]
        or checksum(source) != result["submitted_sha256"]
    ):
        raise FinThesisError("Retained merge preparation changed before validation.")
    logs = root / f"validation-{uuid4().hex}"
    logs.mkdir()
    try:
        lifecycle("validate")
        await validate_async(paths, executable, source, config, logs)
        finish_preparation(result, executable, source, digest)
    except (FinThesisError, OSError) as error:
        result["validation_error"] = str(error)
        result["report_path"] = str(logs / "prepare-report.json")
    else:
        result["report_path"] = str(root / "prepare-report.json")
    result["validation_logs"] = str(logs)
    write_job(Path(result["report_path"]), result)
    return result


def copy_runtime(report: dict[str, Any], binary: Path, source: Path, config: Path) -> str:
    digest = checksum(binary)
    shutil.copyfile(source, config)
    report["configuration_origin"] = str(source)
    report["configuration_filename"] = config.name
    report["configuration_path"] = str(config)
    report["configuration_sha256"] = checksum(config)
    return digest


def finish_preparation(report: dict[str, Any], binary: Path, source: Path, digest: str) -> None:
    if checksum(binary) != digest or checksum(source) != report["submitted_sha256"]:
        raise FinThesisError("Managed merge executable or generated job changed during validation.")
    report.update(status="prepared", compatibility="validated", executable_sha256=digest)


def assemble_job(
    paths: ProjectPaths,
    recipe: Recipe | DerivedRecipe,
    name: str,
    identity: int,
    directory: Path,
    selected: list[dict[str, Any]],
    discovery: dict[str, Any],
    *,
    registry: str,
    validate: bool = True,
    dry_run: bool = False,
    preview_work: bool = False,
) -> dict[str, Any]:
    candidates: dict[int, dict[str, Any]] = {}
    if discovery:
        candidates = {item["database_id"]: item for item in discovery["candidates"]}
        for item in selected:
            candidate = candidates[item["database_id"]]
            if (
                any(
                    item[key] != candidate[key]
                    for key in (
                        "namespace",
                        "path",
                        "primary_file",
                        "start_ns",
                        "end_ns",
                        "file_sha256",
                        "manifest_sha256",
                    )
                )
                or str(item["engine_id"]) != candidate["engine_id"]
                or item["registered_path"] != candidate["registered_path"]
                or item["memberships"]
                != [
                    {
                        key: value
                        for key, value in member.items()
                        if key not in {"request_indexes", "overlaps"}
                    }
                    for member in candidate["memberships"]
                ]
            ):
                raise FinThesisError(
                    f"Registry dataset {item['database_id']} changed during preparation."
                )

    streams = assign_ranks(selected, recipe.stream_ranks, candidates)
    selected_coverage = (
        discovery["coverage"] if discovery else coverage(selected, recipe.start_ns, recipe.end_ns)
    )
    output = (paths.datasets_dir / "merged" / str(identity)).absolute()
    if output.exists() or output.is_symlink():
        raise FinThesisError(f"Merge output already exists: {output}")
    source = directory / "merge-job.json"
    job: dict[str, Any] = {
        "job_id": identity,
        "operation": "merge",
        "inputs": [file_input(item) for item in selected],
        "timeline_ordering": recipe.timeline_ordering
        or (
            "causal"
            if any(item.get("requires_causal_timeline") for item in selected)
            else "chronological"
        ),
        "time_range": {"start_ns": recipe.start_ns, "end_ns": recipe.end_ns},
        "output": {"dataset_path": str(output)},
    }
    report: dict[str, Any] = {
        **discovery,
        "environment": database_purpose(),
        "registry_id": registry,
        "status": "generated",
        "compatibility": "not_validated",
        "timeline_ordering": job["timeline_ordering"],
        "recipe": name,
        "job_path": str(source),
        "inputs": selected,
        **({"requested_file_ids": recipe.dataset_ids} if isinstance(recipe, Recipe) else {}),
        **(
            {"requested_publication_ids": recipe.publication_ids}
            if isinstance(recipe, Recipe) and recipe.publication_ids
            else {}
        ),
        "streams": streams,
        "stream_count": len(streams),
        "selected_file_count": len(selected),
        "publication_count": len(publication_selection(selected)),
        "report_path": str(directory / "prepare-report.json"),
        "coverage": selected_coverage,
    }
    if not dry_run and (recipe_snapshot := recipe_evidence()):
        report["recipe_evidence"] = recipe_snapshot
    if validate or preview_work:
        try:
            binary = resolve(paths, "merge")
            settings = effective_runtime(paths, binary, runtime_path(paths))
            index = WorkIndex(paths.root, registry, "merge", directory.name)
            key = merge_key(registry, checksum(binary), job, settings, selected)
            prior_work = asyncio.run(index.peek([key]))
            report["reuse_plan"] = {"work_key": key, "status": "would_execute"}
            if key in prior_work:
                owner, claim, original = prior_work[key]
                if original is None:
                    report["reuse_plan"].update(
                        status="needs_registration_recovery"
                        if output_present(Path(claim["path"]))
                        else "in_progress",
                        attempt=owner,
                    )
                else:
                    asyncio.run(
                        verify_reused_merge(paths, index, binary, selected, settings, original)
                    )
                    report["reuse_plan"].update(status="would_reuse", path=original["path"])
                    if not dry_run:
                        result: dict[str, Any] = {
                            **original,
                            "disposition": "reused",
                            "reuse_message": READY_MESSAGE,
                            "engine_execution_skipped": True,
                            "canonical_execution_id": original["execution_id"],
                            "execution_id": directory.name,
                            "recipe": name,
                            "report_path": str(directory / "reuse-result.json"),
                            "requested_output_path": str(output),
                            "reuse_plan": report["reuse_plan"],
                        }
                        write_job(Path(result["report_path"]), result)
                        return result
        except (FinThesisError, OSError, ValueError, KeyError) as error:
            report["reuse_plan"] = {"status": "blocked", "reason": str(error)}
    if dry_run:
        report.update(
            status="planned",
            dry_run=True,
            compatibility="not_validated",
            planned_output_path=str(output),
            configuration_origin=str(paths.engine_config_dir / "merge.toml"),
        )
        return report
    directory.mkdir(parents=True, exist_ok=False)
    write_job(source, job)
    report["submitted_sha256"] = checksum(source)
    if validate:
        try:
            binary = resolve(paths, "merge")
            runtime = runtime_path(paths)
            config = directory / runtime.name
            digest = copy_runtime(report, binary, runtime, config)
            validate_job(paths, binary, source, config)
            finish_preparation(report, binary, source, digest)
        except (FinThesisError, OSError) as error:
            report["validation_error"] = str(error)
        write_job(directory / "prepare-report.json", report)
    return report


def verify_output(
    paths: ProjectPaths,
    source: Path,
    binary: Path,
    selected: list[dict[str, Any]],
    expected: dict[str, Any],
) -> dict[str, Any]:
    try:
        return bind_job(validate_publication(paths, source, binary), selected, expected)
    except (ValueError, KeyError, TypeError) as error:
        raise FinThesisError(f"Invalid merge output evidence: {error}") from error


def same_inputs(saved: list[dict[str, Any]], selected: list[dict[str, Any]]) -> bool:
    # Older receipts carried an inferred stream and predate explicit registered path fields.
    if len(saved) != len(selected):
        return False
    for previous, current in zip(saved, selected, strict=True):
        if "requires_causal_timeline" not in previous:
            current = {
                key: value for key, value in current.items() if key != "requires_causal_timeline"
            }
        if "stream_rank" not in previous:
            previous = {key: value for key, value in previous.items() if key != "stream_id"}
            current = {
                key: value
                for key, value in current.items()
                if key not in {"stream_id", "stream_rank", "content_type"}
            }
        if "registered_path" not in previous and "manifest_path" not in previous:
            previous["registered_path"] = str(Path(previous["path"]) / previous["primary_file"])
            previous["manifest_path"] = str(Path(previous["path"]) / "manifest.json")
        if previous != current:
            return False
    return True


def execute(
    paths: ProjectPaths, source: Path, *, lifecycle: Lifecycle = lambda _: None
) -> dict[str, Any]:
    return asyncio.run(execute_async(paths, source, standalone=True, lifecycle=lifecycle))


async def execute_async(
    paths: ProjectPaths,
    source: Path,
    *,
    standalone: bool = False,
    execution_directory: Path | None = None,
    historical: Path | None = None,
    executable: Path | None = None,
    lifecycle: Lifecycle = lambda _: None,
) -> dict[str, Any]:
    managed_started = time.monotonic()
    binary = executable or resolve(paths, "merge")
    directory = execution_directory or paths.runs_dir / f"merge-execute-{uuid4().hex}"
    directory.mkdir(parents=True, exist_ok=False)
    pinned = directory / "finthesis-merge"
    digest = checksum(binary)
    shutil.copyfile(binary, pinned)
    pinned.chmod(0o755)
    if checksum(pinned) != digest:
        raise FinThesisError("Managed merge executable changed during execution preparation.")
    submission = directory / "submitted-merge.json"
    await joined_io(lambda: submission.write_bytes(source.read_bytes()))
    submitted_sha = checksum(submission)
    report = source.parent / "prepare-report.json"
    prepared = read_json(report) if report.is_file() else {}
    await joined_io(inherit_recipe, RunOperation.MERGE, prepared.get("recipe_evidence", {}))
    runtime = (
        source.parent / str(prepared.get("configuration_filename", "general.toml"))
        if prepared.get("configuration_sha256") is not None
        else paths.runtime_config("merge", historical)
    )
    config = directory / runtime.name
    origin = prepared.get("configuration_origin", str(runtime))
    shutil.copyfile(runtime, config)
    configuration_sha256 = checksum(config)
    settings = await joined_io(effective_runtime, paths, pinned, config)
    job = read_json(submission)
    registry = await selected_registry_id(paths.root)
    if prepared.get("registry_id") is not None:
        require_registry(prepared, registry)
    elif not is_testing():
        raise FinThesisError("Prepare this merge job again in production.")
    admission = await joined_io(registered_inputs, paths, pinned)
    with pinned_registry(registry):
        expected_publications = prepared.get("requested_publication_ids")
        if expected_publications is None:
            selected = await select_inputs(paths, job=job, engine_admission=admission)
        else:
            selected = await select_inputs(
                paths,
                job=job,
                expected_publications=expected_publications,
                engine_admission=admission,
            )
    if prepared and (
        prepared.get("submitted_sha256") != submitted_sha
        or (
            prepared.get("executable_sha256") is not None
            and prepared["executable_sha256"] != digest
        )
        or not same_inputs(prepared.get("inputs", []), selected)
        or (
            prepared.get("configuration_sha256") is not None
            and prepared["configuration_sha256"] != configuration_sha256
        )
    ):
        raise FinThesisError("Prepared merge job, selected inputs, executable or runtime changed.")
    intent = directory / "execution-intent.json"
    result_path = directory / "execution-result.json"
    output = Path(job["output"]["dataset_path"])
    engine_result_path = directory / "engine-result.json"
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "operation": "merge",
        "environment": database_purpose(),
        "registry_id": registry,
        "execution_id": directory.name,
        "job_id": job["job_id"],
        "recipe": prepared.get("recipe"),
        "submission_path": str(submission),
        "submitted_sha256": submitted_sha,
        "executable_sha256": digest,
        "configuration_sha256": configuration_sha256,
        "configuration_path": str(config),
        "configuration_origin": origin,
        "effective_runtime": settings,
        "inputs": selected,
        "coverage": coverage(selected, **job["time_range"]),
        "path": str(output),
        "report_path": str(result_path),
        "execution_receipt": str(intent),
        "engine_result_path": str(engine_result_path),
        "recovery": f"ft merge register {shlex.quote(str(intent))} {database_flag()}",
        "execution": "running",
        "verification": "not_started",
        "registration": "not_started",
        "counts": {"requested": 1, "successful": 0, "failed": 0, "registered": 0},
    }
    key = merge_key(registry, digest, job, settings, selected)
    index = WorkIndex(paths.root, registry, "merge", directory.name)
    candidate = {"report_path": str(result_path), "path": str(output), "intent": str(intent)}

    async def recover_candidate(_key: str, _owner: str, source: Path) -> None:
        await register(paths, source, require_pinned=True, lifecycle=lifecycle)

    await index.recover_committed([key], recover_candidate)
    existing = await index.acquire({key: candidate})
    if key in existing:
        _, _, original = existing[key]
        assert original is not None
        await verify_reused_merge(paths, index, pinned, selected, settings, original)
        reused: dict[str, Any] = {
            **original,
            "disposition": "reused",
            "reuse_message": READY_MESSAGE,
            "engine_execution_skipped": True,
            "canonical_execution_id": original["execution_id"],
            "execution_id": directory.name,
            "report_path": str(result_path),
            "requested_submission_path": str(submission),
            "requested_output_path": str(output),
            "execution_intent_reference": original["execution_receipt"],
        }
        write_job(result_path, reused)
        return reused
    try:
        # The approved executable performs the complete admission checks in
        # --job before opening staging. A second --validate-job would hash all
        # inputs again without closing the validation/execution race.
        if not (
            admission
            and prepared.get("compatibility") == "validated"
            and prepared.get("executable_sha256") == digest
            and prepared.get("configuration_sha256") == configuration_sha256
            and prepared.get("submitted_sha256") == submitted_sha
        ):
            if standalone:
                validate_job(paths, pinned, submission, config)
            else:
                await validate_async(paths, pinned, submission, config, directory)
        receipt["work_key"] = key
        sync_submission(submission)
        if (
            checksum(submission) != submitted_sha
            or checksum(pinned) != digest
            or checksum(config) != configuration_sha256
        ):
            raise FinThesisError("Validated merge job or executable changed before launch.")
        write_job(intent, receipt)
    except BaseException:
        await index.release([key])
        raise
    try:
        lifecycle("execute")
        started = time.monotonic()
        argv = [
            str(pinned),
            *(["--registered-inputs"] if admission else []),
            "--job",
            str(submission),
            "--project-root",
            str(paths.root),
            "--config",
            str(config),
            "--result-file",
            str(engine_result_path),
        ]
        if standalone:
            code, interrupted = run_process(argv, paths.root, directory)
        else:
            code, interrupted = await supervise(argv, paths.root, directory)
    except OSError as error:
        receipt.update(
            status="failed",
            execution="failed",
            error=str(error),
            managed_elapsed_ms=int((time.monotonic() - managed_started) * 1000),
        )
        write_job(result_path, receipt)
        if not await joined_io(output_present, output):
            await index.release([key])
        return receipt
    receipt.update(
        engine_elapsed_ms=int((time.monotonic() - started) * 1000),
        engine_finished_at=datetime.now(UTC).isoformat(),
        exit_code=code,
        execution="interrupted" if interrupted else "failed" if code else "complete",
        status="interrupted" if interrupted else "failed",
    )
    diagnostics = directory / "engine-stderr.log"
    if diagnostics.is_file():
        receipt["engine_diagnostics_path"] = str(diagnostics)
    supplied = None
    if engine_result_path.is_file():
        try:
            received = time.monotonic_ns()
            receipt["engine_result"] = read_json(engine_result_path)
            supplied = receipt["engine_result"].pop("registration_evidence", None)
            receipt["evidence_received_ms"] = (time.monotonic_ns() - received) // 1_000_000
            receipt["evidence_received_at"] = datetime.now(UTC).isoformat()
        except (OSError, FinThesisError) as error:
            receipt["error"] = str(error)
    if not interrupted and code != 0:
        receipt["error"] = receipt.get("engine_result", {}).get(
            "error",
            "Engine failed. Inspect the execution directory and the retained terminal diagnostics.",
        )
    write_job(
        directory / "engine-outcome.json",
        {
            **receipt,
            "status": "running" if code == 0 and not interrupted else receipt["status"],
        },
    )
    try:
        if code == 0 and not interrupted:
            lifecycle("verify")
            try:
                engine_result = receipt.get("engine_result")
                if engine_result != {
                    "schema_version": 1,
                    "kind": "merge_result",
                    "status": "complete",
                    "job_id": job["job_id"],
                    "dataset_path": str(output),
                    "manifest_path": str(output / "manifest.json"),
                }:
                    raise FinThesisError("Merge engine returned inconsistent publication evidence.")
                if supplied is None and not admission:
                    supplied = await joined_io(
                        lambda: validate_publication(paths, output, pinned, legacy_only=True)
                    )
                evidence = bind_job(registration_evidence(supplied, output), selected, job)
                if evidence.get("effective_runtime") != settings:
                    raise FinThesisError("Committed merge runtime differs from execution intent.")
            except (FinThesisError, OSError, ValueError, KeyError, TypeError) as error:
                receipt.update(verification="failed", error=str(error))
            else:
                receipt.update(
                    verification="verified",
                    publication="committed",
                    dataset={
                        **evidence["manifest"],
                        "bytes_written": evidence["bytes_written"],
                        "engine_dataset_id": evidence["engine_dataset_id"],
                        "manifest_sha256": evidence["manifest_sha256"],
                    },
                )
                receipt["counts"].update(
                    successful=1,
                    verified_publications=1,
                    verified_primary_files=evidence["manifest"]["files_written"],
                )
                result = await persist_outputs(
                    paths, [evidence], directory, receipt, lifecycle, register=register_verified
                )
                if result["registration"] == "registered":
                    receipt.update(
                        status="complete",
                        catalogue_dataset_ids=result["catalogue_dataset_ids"],
                        publications=result["publications"],
                    )
                    receipt["counts"].update(
                        registered=len(result["catalogue_dataset_ids"]), **result["counts"]
                    )
                    receipt.pop("recovery")
                else:
                    receipt["registration_error"] = result["error"]
    except (KeyboardInterrupt, asyncio.CancelledError):
        interrupted = True
        receipt.update(status="interrupted")
    if not interrupted and not receipt["counts"]["successful"]:
        receipt["counts"]["failed"] = 1
    receipt["finished_at"] = datetime.now(UTC).isoformat()
    receipt["managed_elapsed_ms"] = int((time.monotonic() - managed_started) * 1000)
    write_job(result_path, receipt)
    if receipt["status"] == "complete":
        await index.complete(key, receipt, recovery=True)
    elif not await joined_io(output_present, output):
        await index.release([key])
    return receipt


async def verify_reused_merge(
    paths: ProjectPaths,
    index: WorkIndex,
    binary: Path,
    selected: list[dict[str, Any]],
    settings: dict[str, Any],
    original: dict[str, Any],
) -> None:
    original_submission = Path(original["submission_path"])
    if checksum(original_submission) != original["submitted_sha256"]:
        raise FinThesisError("Canonical merge submission changed.")
    previous_job = read_json(original_submission)
    # Reuse bypasses --job. Validate selected normalized pins explicitly when
    # there is no computation to admit them.
    reviewed = await select_inputs(paths, job=previous_job, recovery=True)
    if not same_inputs(selected, reviewed):
        raise FinThesisError("Canonical merge inputs changed.")
    committed = await joined_io(
        verify_output, paths, Path(original["path"]), binary, selected, previous_job
    )
    if (
        committed["manifest_sha256"] != original["dataset"]["manifest_sha256"]
        or committed["effective_runtime"] != settings
    ):
        raise FinThesisError("Canonical merge evidence changed.")
    await index.verify_registered(original, original["path"], committed["inventory_sha256"])


async def register(
    paths: ProjectPaths,
    source: Path,
    *,
    lifecycle: Lifecycle = lambda _: None,
    require_pinned: bool = False,
) -> dict[str, Any]:
    binary = None
    supplied = None
    intent = None
    selected_primary = None
    lifecycle("verify")
    if source.name == "execution-intent.json":
        intent = read_json(source)
        if intent.get("operation") != "merge":
            raise FinThesisError("Expected a managed merge execution receipt.")
        require_registry(intent, await selected_registry_id(paths.root))
        directory = (await asyncio.to_thread(source.resolve)).parent
        pinned = compatibility.existing_name(directory / "finthesis-merge")
        if pinned.is_file() and checksum(pinned) == intent["executable_sha256"]:
            binary = pinned
        elif require_pinned:
            raise FinThesisError("Pinned merge executable changed or is unavailable.")
        submission = directory / "submitted-merge.json"
        if checksum(submission) != intent["submitted_sha256"]:
            raise FinThesisError("Recovery submission differs from merge execution intent.")
        job = read_json(submission)
        source = Path(job["output"]["dataset_path"])
    else:
        source, selected_primary = primary_reference(source)
        binary = resolve(paths, "merge")
        supplied = await joined_io(validate_publication, paths, source, binary)
        job = supplied["resolved_job"]
    binary = binary or resolve(paths, "merge")
    if intent is not None:
        with pinned_registry(intent["registry_id"]):
            selected = await select_inputs(paths, job=job, recovery=True)
    else:
        selected = await select_inputs(paths, job=job, recovery=True)
    if intent is not None and not same_inputs(intent["inputs"], selected):
        raise FinThesisError("Recovery inputs differ from merge execution intent.")
    try:
        if supplied is None:
            supplied = await joined_io(validate_publication, paths, source, binary)
        evidence = bind_job(supplied, selected, job)
    except (ValueError, KeyError, TypeError) as error:
        raise FinThesisError(f"Invalid merge output evidence: {error}") from error
    if intent and "effective_runtime" in intent:
        if evidence["effective_runtime"] != intent["effective_runtime"]:
            raise FinThesisError("Committed merge runtime differs from execution intent.")
    if selected_primary is not None:
        evidence["selected_primary"] = selected_primary
    directory = paths.runs_dir / f"merge-register-{uuid4().hex}"
    if intent is not None:
        result = await persist_outputs(
            paths, [evidence], directory, intent, lifecycle, register=register_verified
        )
    else:
        lifecycle("register")
        result = await register_verified(
            paths,
            [evidence],
            receipt_directory=directory,
            progress=lambda phase: lifecycle(f"register.{phase}"),
        )
    result["verification"] = "verified"
    result.pop("evidence", None)
    if intent and intent.get("work_key") and result["registration"] == "registered":
        index = WorkIndex(paths.root, intent["registry_id"], "merge", intent["execution_id"])
        recovered = {
            **intent,
            **result,
            "status": "complete",
            "verification": "verified",
            "execution": "complete",
            "dataset": {
                **evidence["manifest"],
                "bytes_written": evidence["bytes_written"],
                "engine_dataset_id": evidence["engine_dataset_id"],
                "manifest_sha256": evidence["manifest_sha256"],
            },
        }
        await index.complete(intent["work_key"], recovered, recovery=True)
    return result
