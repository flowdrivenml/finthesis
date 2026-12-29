"""Bounded read-only research history for one resolved project at a time."""

import asyncio
from itertools import islice
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from forge.datastore import reads
from forge.datastore.store import Store
from forge.lab import Research, tracking
from forge.lab.optimization import baselines
from forge.lab.tracking import registry
from forge.shared.database import old_registry
from forge.shared.errors import FinThesisError
from forge.shared.presentation.redaction import sensitive_field
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import my_reads

LIMIT = 25
type Offset = Annotated[int, Query(ge=0, le=10_000_000)]
type Digest = Annotated[str, Query(pattern="^[0-9a-f]{64}$")]


class HistoryPage(BaseModel):
    rows: list[dict[str, str]]
    next_offset: int | None
    issues: int = 0
    truncated: bool = False


class Observation(BaseModel):
    section: str
    label: str
    value: str


class Evidence(BaseModel):
    digest: str
    run: str
    rows: list[Observation]
    changes: list[str]
    truncated: bool
    # The notebook can be told to read this result's files again.
    same_files: bool = False


class SameFiles(BaseModel):
    notebook: str


class Results(BaseModel):
    first: Evidence
    second: Evidence | None = None
    comparison: list[Observation] = Field(default_factory=list[Observation])


def text(value: object) -> str:
    clean = safe_text(str(value))
    if clean.startswith(("/", "file:", "~", "http:", "https:")):
        return "[private location]"
    return clean[:256] + "…" if len(clean) > 256 else clean


def _evidence(record: dict[str, Any], digest: str, changes: tuple[str, ...] = ()) -> Evidence:
    rows: list[Observation] = []
    limit = 100
    truncated = False
    for section in ("metrics", "parameters", "artifacts"):
        entries = record[section]
        truncated |= len(entries) > limit
        for key, item in islice(entries.items(), limit):
            if sensitive_field(key):
                value = "[redacted]"
            elif section == "metrics":
                value = f"{item['value']['value']} {item['unit']} · {item['meaning']} ({item['value']['type']})"
            elif section == "parameters":
                value = f"{item['value']} ({item['type']})"
            else:
                value = str(item)
            rows.append(Observation(section=section, label=key, value=text(value)))
    selection: dict[str, Any] = record.get("selection") or {}
    for label, value in (
        ("Input streams", len(record["inputs"])),
        ("Evidence fingerprints", len(record["evidence_at_preparation"])),
        ("Created · ns", record.get("created_ns")),
        ("Snapshot digest", record.get("snapshot_digest")),
        ("Reproduced from", record.get("reproduced_from")),
        ("Completed at selection", selection.get("completed")),
        ("Completed at registration", record.get("trial_observation", {}).get("completed")),
    ):
        if value is not None:
            rows.append(Observation(section="provenance", label=label, value=str(value)))
    return Evidence(
        digest=digest,
        run=record["run_id"],
        rows=rows,
        changes=[text(item) for item in changes[:limit]],
        truncated=truncated or len(changes) > limit,
    )


def _with_data(found: Evidence, store: Store, payload: dict[str, Any]) -> Evidence:
    """What the result read from My data, and what a new run would read instead."""
    for read in my_reads.of_result(payload):
        count = read.omitted or len(read.files)
        found.rows.append(
            Observation(
                section="data",
                label=text(read.name),
                value=", ".join(
                    filter(None, (f"{count:,} file{'' if count == 1 else 's'}", reads.span(read)))
                ),
            )
        )
        found.changes += [
            f"{text(read.name)}: {part}" for part in my_reads.said(store, read) if part
        ]
        found.same_files = my_reads.notebook_of(payload) is not None
    return found


def _comparison(record: dict[str, Any]) -> list[Observation]:
    rows: list[Observation] = []
    for key in (
        "matching_inputs",
        "matching_metric_definitions",
        "matching_evaluation",
        "directly_related",
        "reproducibility",
        "independently_verified",
    ):
        value = record[key]
        rows.append(
            Observation(
                section="comparison",
                label=key.replace("_", " "),
                value="Unknown" if value is None else str(value),
            )
        )
    rows.append(
        Observation(
            section="comparison",
            label="missing evidence",
            value=", ".join(record["missing_evidence"]) or "None reported",
        )
    )
    for name, changes in record["differences"].items():
        if changes:
            rows.append(
                Observation(
                    section="differences",
                    label=name.replace("_", " "),
                    value=text(", ".join(changes[:25])) + ("…" if len(changes) > 25 else ""),
                )
            )
    return rows


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/history/{project}")
    paths = context.paths

    def resolve(project: UUID) -> Research:
        selected = Research.open(str(project), root=paths.root, data_root=paths.data_root)
        if selected.project.id != str(project):
            raise HTTPException(409, "Project identity changed. Select a project again.")
        return selected

    @api.get("/studies")
    def studies(project: UUID, offset: Offset = 0) -> HistoryPage:
        page = baselines.discover(resolve(project), offset=offset, limit=LIMIT)
        return HistoryPage(
            rows=[
                dict(
                    study=item["study_id"],
                    digest=item["digest"],
                    revision=str(item["revision"]),
                    objectives=text(", ".join(item["objectives"])),
                    ceiling=str(item["trial_ceiling"] or "Unknown"),
                    storage="Declaration only"
                    if not item["backend"]
                    else ("Unavailable" if item["trial_ceiling"] is None else "Persistent"),
                )
                for item in page["studies"]
            ],
            next_offset=page["next_offset"],
            issues=len(page["issues"]),
            truncated=page["truncated"],
        )

    @api.get("/studies/{study}")
    def trials(project: UUID, study: UUID, digest: Digest, offset: Offset = 0) -> HistoryPage:
        from forge.lab.optimization.sessions import history

        try:
            page = history(resolve(project), study, digest=digest, offset=offset, limit=LIMIT)
        except (ValueError, KeyError, OSError) as exc:
            raise HTTPException(
                409, "Check the study digest and close its active writer before inspecting trials."
            ) from exc
        return HistoryPage(
            rows=[
                dict(
                    trial=str(item["number"]),
                    state=item["state"],
                    objectives=text(", ".join(map(str, item["values"] or [])) or "Unavailable"),
                    parameters=text(
                        ", ".join(
                            f"{key}={'[redacted]' if sensitive_field(key) else text(value)}"
                            for key, value in item["parameters"].items()
                        )
                        or "None"
                    ),
                )
                for item in page["trials"]
            ],
            next_offset=page["next_offset"],
        )

    @api.get("/snapshots")
    def snapshots(project: UUID, offset: Offset = 0) -> HistoryPage:
        page = tracking.discover(resolve(project), offset=offset, limit=LIMIT)
        return HistoryPage(
            rows=[
                dict(
                    run=str(item.run_id),
                    created_ns=str(item.created_ns),
                    metrics=str(item.metrics),
                    artifacts=str(item.artifacts),
                    digest=item.digest,
                )
                for item in page.summaries
            ],
            next_offset=page.next_offset,
            issues=len(page.issues),
            truncated=page.truncated,
        )

    @api.get("/snapshots/{run}")
    def verify(project: UUID, run: UUID, digest: Digest) -> Results:
        try:
            saved = tracking.inspect(resolve(project), run)
        except (ValueError, OSError) as exc:
            raise HTTPException(
                409, "Snapshot verification failed. Check the manifest and retained files."
            ) from exc
        if saved.manifest["sha256"] != digest:
            raise HTTPException(409, "The snapshot changed. Refresh the list.")
        payload = saved.manifest["result"]
        return Results(
            first=_with_data(_evidence(payload, digest, saved.changes), Store(paths), payload)
        )

    @api.post("/snapshots/{run}/same-files")
    def same_files(project: UUID, run: UUID) -> SameFiles:
        try:
            saved = tracking.inspect(resolve(project), run)
            return SameFiles(
                notebook=my_reads.use_result(context, project, saved.manifest["result"])
            )
        except (FinThesisError, ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from None

    @api.post("/results/{result}/same-files")
    async def registered_files(project: UUID, result: UUID) -> SameFiles:
        async with old_registry.reading(paths.root, testing=context.testing) as connection:
            try:
                if connection is None:
                    raise KeyError(result)
                record = await registry.detail(connection, result)
            except (ValueError, KeyError) as error:
                raise HTTPException(409, "Refresh the list.") from error
        if record["project_id"] != str(project):
            raise HTTPException(409, "Select results belonging to this project.")
        try:
            return SameFiles(
                notebook=await asyncio.to_thread(
                    my_reads.use_result, context, project, record["payload"]
                )
            )
        except (FinThesisError, OSError) as error:
            raise HTTPException(409, str(error)) from None

    @api.get("/results")
    async def results(project: UUID, offset: Offset = 0) -> HistoryPage:
        await asyncio.to_thread(resolve, project)
        async with old_registry.reading(paths.root, testing=context.testing) as connection:
            page = (
                await registry.results(connection, project, limit=LIMIT + 1, offset=offset)
                if connection
                else []
            )
        return HistoryPage(
            rows=[
                dict(
                    result=item["result_id"],
                    run=item["run_id"],
                    registered=item["registered_at"],
                    digest=item["digest"],
                )
                for item in page[:LIMIT]
            ],
            next_offset=offset + LIMIT if len(page) > LIMIT else None,
        )

    @api.get("/results/{result}")
    async def inspect(project: UUID, result: UUID, other: UUID | None = None) -> Results:
        await asyncio.to_thread(resolve, project)

        def evidence(record: dict[str, Any]) -> Evidence:
            if record["project_id"] != str(project):
                raise HTTPException(409, "Select results belonging to this project.")
            payload = record["payload"]
            return _with_data(_evidence(payload, record["digest"]), Store(paths), payload)

        async with old_registry.reading(paths.root, testing=context.testing) as connection:
            try:
                if connection is None:
                    raise KeyError(result)
                if other is None:
                    return Results(first=evidence(await registry.detail(connection, result)))
                if result == other:
                    raise HTTPException(422, "Choose two distinct results.")
                comparison = await registry.compare(connection, result, other)
                return Results(
                    first=evidence(comparison["left"]),
                    second=evidence(comparison["right"]),
                    comparison=_comparison(comparison),
                )
            except (ValueError, KeyError) as exc:
                raise HTTPException(
                    409, "Cannot verify this registered result. Refresh the list."
                ) from exc

    return api
