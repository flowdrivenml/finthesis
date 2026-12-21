"""Registry-scoped dataset checks and reviewed metadata maintenance."""

import hashlib
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.datasets import migration, workspace_inventory
from forge.datasets.query import DatasetRequest, browse
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext

type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type FileId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]


class FilePage(BaseModel):
    files: list[str]
    more: bool


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=180)
    file: FileId | None = None


class Refresh(Target):
    digest: Digest


class Verification(BaseModel):
    scope: str
    status: str
    checksum: str | None = None
    artifacts_checked: str | None = None


class SummaryPlan(BaseModel):
    file: str
    registry: str
    memberships: str
    digest: str
    status: Literal["review", "refreshed"]


class MigrationItem(BaseModel):
    legacy_id: str
    primary_files: str
    status: Literal["conflict", "eligible", "registered"]
    publication: str | None = None


class MigrationPlan(BaseModel):
    registry: str
    items: list[MigrationItem]
    conflicts: str
    digest: str
    applied: bool


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: Digest


def _digest(*values: object) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


async def _scope(
    ctx: ApplicationContext, key: str, file: str | None = None, offset: int = 0
) -> FilePage:
    from forge.studio.datasets import lookup

    row, raw, _ = await lookup(ctx, key)
    if row.stage not in {"Normalized", "Merged"} or not row.publication:
        raise HTTPException(422, "Choose a registered primary file.")
    if file and int(file) >= 2**63:
        raise HTTPException(422, "Check the file ID.")
    # Only an exact stream's files are in scope for a normalized row.
    files = json.dumps(raw["primary_files"]) if row.stage == "Normalized" else None
    async with workspace_inventory.readonly(ctx.paths) as connection:
        query = await connection.execute(
            """SELECT id FROM historical_datasets WHERE publication_id=? AND status='complete'
               AND primary_file IS NOT NULL AND (? IS NULL OR id=?)
               AND (? IS NULL OR id IN (SELECT value FROM json_each(?)))
               ORDER BY id LIMIT 51 OFFSET ?""",
            (int(row.publication), file, file, files, files, offset),
        )
        ids = await query.fetchall()
    if file and not ids:
        raise HTTPException(409, "Choose a current file in this selection.")
    return FilePage(files=[str(item[0]) for item in ids[:50]], more=len(ids) > 50)


async def _verify(ctx: ApplicationContext, request: Target) -> Verification:
    from forge.studio.datasets import lookup

    if request.file:
        await _scope(ctx, request.key, request.file)
        args = DatasetRequest("verify", id=int(request.file))
    else:
        row, _, _ = await lookup(ctx, request.key)
        if row.stage != "Converted" or not row.output_ref:
            raise HTTPException(422, "Select a primary file or indexed conversion.")
        args = DatasetRequest("verify", output_ref=row.output_ref)
    try:
        result = await browse(ctx.paths, args, detailed=False)
        return Verification(
            scope=result["scope"],
            status=result["status"],
            checksum=result.get("file_sha256"),
            artifacts_checked=str(result["artifacts_checked"])
            if "artifacts_checked" in result
            else None,
        )
    except (FinThesisError, OSError, ValueError, KeyError) as exc:
        raise HTTPException(
            409,
            "Verification failed. Check file availability, the shared manifest and retained fingerprints.",
        ) from exc


async def _summary(ctx: ApplicationContext, request: Target) -> SummaryPlan:
    if request.file is None:
        raise HTTPException(422, "Refresh requires a primary file.")
    await _scope(ctx, request.key, request.file)
    registry = await selected_registry_id(ctx.paths.root)
    file_id = int(request.file)
    try:
        current = await browse(ctx.paths, DatasetRequest("show", id=file_id), detailed=False)
        candidate = await browse(
            ctx.paths, DatasetRequest("refresh-summary", id=file_id, dry_run=True), detailed=False
        )
        digest = _digest(registry, request.key, current, candidate)
        if isinstance(request, Refresh):
            if digest != request.digest:
                raise HTTPException(409, "File metadata changed. Review the summary again.")
            await browse(ctx.paths, DatasetRequest("refresh-summary", id=file_id), detailed=False)
        return SummaryPlan(
            file=request.file,
            registry=registry,
            digest=digest,
            memberships=str(len(candidate["summary"]["memberships"])),
            status="refreshed" if isinstance(request, Refresh) else "review",
        )
    except (FinThesisError, OSError, ValueError, KeyError, RuntimeError) as exc:
        raise HTTPException(
            409, "The file or its retained publication evidence is unavailable."
        ) from exc


async def _migration(ctx: ApplicationContext, approval: Approval | None = None) -> MigrationPlan:
    registry = await selected_registry_id(ctx.paths.root)
    result = await migration.migrate(ctx.paths, dry_run=True, reviewed={})
    records: list[dict[str, Any]] = result["publications"]
    digest = _digest(registry, ctx.testing, result)
    if approval:
        eligible = {r["legacy_dataset_id"]: r for r in records if "conflict" not in r}
        if approval.digest != digest or not eligible:
            raise HTTPException(409, "No matching eligible migration. Review this registry again.")
        result = await migration.migrate(ctx.paths, dry_run=False, reviewed=eligible)
        records = result["publications"]
    items = [
        MigrationItem(
            legacy_id=str(r["legacy_dataset_id"]),
            primary_files=str(len(r.get("primary_files", []))),
            status="conflict" if "conflict" in r else "registered" if approval else "eligible",
            publication=str(r["publication_id"]) if r.get("publication_id") else None,
        )
        for r in records
    ]
    return MigrationPlan(
        registry=registry,
        digest=digest,
        items=items,
        conflicts=str(result["conflict_count"]),
        applied=bool(approval),
    )


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()

    @api.get("/datasets/{key}/files")
    async def files(key: str, offset: Annotated[int, Query(ge=0, le=10000000)] = 0) -> FilePage:
        return await _scope(context, key, offset=offset)

    @api.post("/datasets/checks/verify")
    async def verify(request: Target) -> Verification:
        return await _verify(context, request)

    @api.post("/datasets/checks/summary/review")
    async def review(request: Target) -> SummaryPlan:
        return await _summary(context, request)

    @api.post("/datasets/checks/summary/confirm")
    async def refresh(request: Refresh) -> SummaryPlan:
        with WorkspaceOwnership(context.paths):
            return await _summary(context, request)

    @api.post("/datasets/checks/migration/review")
    async def migration_review() -> MigrationPlan:
        return await _migration(context)

    @api.post("/datasets/checks/migration/confirm")
    async def migrate(approval: Approval) -> MigrationPlan:
        with WorkspaceOwnership(context.paths):
            return await _migration(context, approval)

    return api
