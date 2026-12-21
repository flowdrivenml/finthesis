"""Read-only settings and exact, single-use local maintenance reviews."""

import asyncio
import shutil
import time
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Annotated, Literal, cast
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.historical.engine import managed
from forge.historical.engine.pipeline_runtime import PipelineConfiguration
from forge.historical.engine.runtime_config import RuntimeConfiguration, parse_document
from forge.shared.database.backup import backup
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    registry_id,
    selected_registry_id,
)
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.storage import browsing, cleanup, cleanup_plans
from forge.storage.models import StorageFilters
from forge.storage.service import maintain
from forge.studio.doctor import checks

type Operation = Literal["verify", "reconcile", "prune", "delete", "backup"]
type Section = Literal["application", "normalize", "merge", "convert", "pipeline"]


class Setting(BaseModel):
    field: str
    value: str
    source: str


def settings(ctx: ApplicationContext, section: Section) -> list[Setting]:
    if section == "application":
        app = ctx.settings
        sources = ctx.configuration_report()["setting_sources"]
        # Never return a user-defined path, editor command or arbitrary TOML.
        values = {
            "version": app.version,
            "presentation.mode": app.presentation.mode,
            "presentation.color": app.presentation.color,
            "presentation.editor": "Configured" if app.presentation.editor else "Automatic",
            "storage.data_root": "Workspace data"
            if app.storage.data_root == "data"
            else "Custom location",
            **{"http." + name: value for name, value in app.http.model_dump().items()},
        }
        return [
            Setting(
                field=name,
                value=str(value),
                source="Application TOML" if sources[name] else "Default",
            )
            for name, value in values.items()
        ]
    if section == "pipeline":
        pipeline = PipelineConfiguration(ctx.paths)
        fields = pipeline.fields(pipeline.snapshot())
    else:
        config = RuntimeConfiguration(ctx.paths, section)
        data = config.snapshot().data
        document = parse_document(data)
        effective = config.validate(data)
        fields = [
            config.describe(field, document, effective) for field in config.schema()["fields"]
        ]
    result: list[Setting] = []
    for field in fields:
        key = str(field["path"])
        value = field["effective"]
        if key.endswith("scratch_path"):
            value = "Configured location"
        source = (
            f"{section}.toml"
            if field["configured_path"]
            else ("Inherited" if section == "pipeline" else "Engine default")
        )
        result.append(
            Setting(field=key, value=str(value) if value is not None else "Unset", source=source)
        )
    return result


class ArchivePage(BaseModel):
    rows: list[dict[str, str]]
    total: str
    recorded_bytes: str
    unknown_sizes: str
    free_bytes: str
    more: bool


async def archives(ctx: ApplicationContext, filters: StorageFilters, grouped: bool) -> ArchivePage:
    async with (
        database_connection(database_dsn(ctx.paths.root)) as connection,
        connection.transaction(readonly=True),
    ):
        if grouped:
            page = await browsing.coverage(connection, ctx.paths.raw_dir, filters)
            columns = (
                "earliest_start",
                "latest_end_exclusive",
                "local_file_count",
                "gap_count",
                "unknown_interval_count",
                "recorded_bytes",
            )
        else:
            page = await browsing.list_archives(connection, ctx.paths.raw_dir, filters)
            columns = ("id", "status", "bytes_written", "start_at", "end_at", "last_verified_at")
    columns += (
        "exchange",
        "market_category",
        "instrument_type",
        "scope_identifier",
        "origin",
        "data_type",
        "feed",
    )
    rows = cast(list[dict[str, object]], page["coverage" if grouped else "archives"])
    totals = cast(dict[str, int], page["totals"])
    pagination = cast(dict[str, object], page["pagination"])
    return ArchivePage(
        rows=[
            {key: safe_text(str(row[key]))[:256] for key in columns if row.get(key) is not None}
            for row in rows
        ],
        total=str(pagination["total"]),
        recorded_bytes=str(totals["recorded_bytes"]),
        unknown_sizes=str(totals["unknown_size_count"]),
        free_bytes=str(shutil.disk_usage(ctx.paths.data_root).free),
        more=bool(pagination["has_more"]),
    )


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Operation
    registry: str
    archive: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")


class StorageReview(BaseModel):
    id: str
    registry: str
    action: Operation
    target: str
    effect: str


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    target: str | None = Field(default=None, max_length=32)


@dataclass(frozen=True)
class Pending:
    review: StorageReview
    expires: float
    digest: str = ""
    plan: cleanup_plans.CleanupPlan | None = None


async def preview(ctx: ApplicationContext, request: Request) -> Pending:
    paths = ctx.paths
    action = request.action
    review = StorageReview(
        id=uuid4().hex, registry=request.registry, action=action, target="", effect=""
    )
    deadline = time.monotonic() + 300
    async with (
        database_connection(database_dsn(paths.root)) as connection,
        connection.transaction(readonly=True),
    ):
        if await registry_id(connection) != request.registry:
            raise HTTPException(409, "Registry changed. Reopen Studio.")
        if action == "backup":
            if not ctx.testing or request.archive is not None:
                raise HTTPException(
                    403, "Backups require the Testing registry and no archive selection."
                )
            review.target = f"data/backups/{review.id}"
            review.effect = "Copy the Testing SQLite registry and configuration TOMLs. Protect this private copy separately. Archive, dataset and run bytes are excluded."
            return Pending(review, deadline)
        if request.archive is None or int(request.archive) > 2**63 - 1:
            raise HTTPException(422, "Select one local archive.")
        identity = int(request.archive)
        review.target = f"local:{identity}"
        if action in ("delete", "prune"):
            plan = await cleanup.preview(
                connection,
                paths,
                StorageFilters(limit=1, status="failed" if action == "prune" else None),
                action,
                archive_id=identity,
            )
            if len(plan.targets) != 1 or plan.targets[0].state != "eligible":
                raise HTTPException(
                    409,
                    "This archive is absent, in use or ineligible. Review its dependencies with ft storage before cleanup.",
                )
            target = plan.targets[0]
            review.effect = f"{target.action.replace('_', ' ').capitalize()}. Up to {target.reclaimable_bytes} bytes will be removed. This cannot be undone. Forge retains a cleanup plan and receipt."
            return Pending(review, deadline, plan=plan)
        row = await cleanup.current_record(connection, paths, identity)
        if row is None:
            raise HTTPException(404, "Archive unavailable in this registry and storage root.")
        review.effect = (
            "Recover the reservation and update the registry. Retain unverified partials."
            if action == "reconcile"
            else "Read the entire file and record its verification status. Missing or corrupt files are flagged."
        )
        return Pending(review, deadline, cleanup_plans.digest(row))


async def apply_archive(ctx: ApplicationContext, pending: Pending) -> str:
    paths = ctx.paths
    request = pending.review
    async with database_connection(database_dsn(paths.root)) as connection:
        if await registry_id(connection) != request.registry:
            raise HTTPException(409, "Registry changed. Review again.")
        if pending.plan is not None:
            # Forge rechecks the digest, registry and exact files under its own workspace lock.
            source = cleanup_plans.save_plan(paths, pending.plan)
            receipt = await cleanup.apply(connection, paths, source, pending.plan)
            return f"Cleanup {receipt['status']}. Receipt {source.with_suffix('.apply.json').name}"
        with WorkspaceOwnership(paths):
            identity = int(request.target.removeprefix("local:"))
            row = await cleanup.current_record(connection, paths, identity)
            if not row or cleanup_plans.digest(row) != pending.digest:
                raise HTTPException(409, "Archive record changed. Review again.")
            result = await maintain(
                connection,
                root=paths.raw_dir,
                reconcile=request.action == "reconcile",
                limit=1,
                archive_id=identity,
            )
            outcomes = cast(list[dict[str, object]], result["outcomes"])
            if len(outcomes) != 1 or "error" in outcomes[0]:
                raise HTTPException(
                    409, "Maintenance was inconclusive. Inspect the file and permissions."
                )
            return (
                f"{request.target} · {outcomes[0].get('verification') or outcomes[0].get('status')}"
            )


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()
    reviews: OrderedDict[str, Pending] = OrderedDict()
    lock = Lock()

    @api.get("/configuration")
    def configuration(section: Section = "application") -> list[Setting]:
        try:
            return settings(context, section)
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409,
                "Cannot validate these settings. Check the managed Engine and its runtime TOML.",
            ) from error

    @api.get("/diagnostics")
    def diagnostics() -> dict[str, str]:
        results = {
            key: value
            for key, value in checks(context).items()
            if key not in {"interpreter", "checkout"} and "/" not in value and "\\" not in value
        }
        for target in managed.inventory(context.paths)["targets"]:
            results[f"Engine · {target['target']}"] = target["status"]
        return results

    @api.get("/storage")
    def storage(
        offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
        search: Annotated[str, Query(max_length=100)] = "",
        grouped: bool = False,
        origin: Literal["remote", "external"] | None = None,
    ) -> ArchivePage:
        return asyncio.run(
            archives(
                context,
                StorageFilters(limit=30, offset=offset, search=search or None, origin=origin),
                grouped,
            )
        )

    @api.post("/storage/preview")
    def propose(request: Request) -> StorageReview:
        try:
            if request.action in ("delete", "prune"):
                with WorkspaceOwnership(context.paths):
                    pending = asyncio.run(preview(context, request))
            else:
                pending = asyncio.run(preview(context, request))
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409, "Workspace busy or archive unavailable. Refresh and retry."
            ) from error
        with lock:
            if len(reviews) >= 32:
                reviews.popitem(last=False)
            reviews[pending.review.id] = pending
        return pending.review

    @api.post("/storage/confirm")
    def confirm(request: Confirmation) -> dict[str, str]:
        with lock:
            pending = reviews.pop(request.id, None)
        if pending is None or pending.expires < time.monotonic():
            raise HTTPException(
                409, "Review expired or already used. Check current status before retrying."
            )
        if pending.plan is not None and request.target != pending.review.target:
            raise HTTPException(409, "Confirm the exact local archive ID. Review again.")
        try:
            if pending.review.action == "backup":
                paths = context.paths
                with WorkspaceOwnership(paths):
                    destination = paths.root / pending.review.target
                    if destination.resolve() != destination or destination.is_symlink():
                        raise HTTPException(
                            409,
                            "A backup destination must be inside the checkout and free of links.",
                        )

                    if (
                        not context.testing
                        or asyncio.run(selected_registry_id(paths.root)) != pending.review.registry
                    ):
                        raise HTTPException(409, "Testing registry changed. Review again.")
                    backup(database_dsn(paths.root), paths, destination)
                return {"message": f"Backup written to {pending.review.target}"}
            return {"message": asyncio.run(apply_archive(context, pending))}
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409, "Workspace busy or storage changed. Check current status and review again."
            ) from error

    return api
