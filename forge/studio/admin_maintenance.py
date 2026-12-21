"""Reviewed bulk archive maintenance and exact testing publication deletion."""

import asyncio
from pathlib import Path
from typing import Annotated, Literal, cast

from fastapi import APIRouter, HTTPException
from pydantic import ConfigDict, Field

from forge.datasets import deduplication, explicit_delete
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    registry_id,
    selected_registry_id,
)
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.storage import cleanup, cleanup_plans
from forge.storage.models import StorageFilters
from forge.storage.service import maintain
from forge.studio.admin_reviews import AdminResult, AdminReview, Input, Reviews

type LocalId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]


class Bulk(Input):
    action: Literal["verify", "reconcile"]
    ids: list[LocalId] = Field(min_length=1, max_length=200)


class ArchiveSelection(StorageFilters):
    model_config = ConfigDict(extra="forbid", str_max_length=180)


class Cleanup(Input):
    action: Literal["prune", "delete"]
    filters: ArchiveSelection | None = None
    plan: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    overlap: bool = False


class Duplicates(Input):
    operation: Literal["normalize", "merge", "convert", "all"]


class Publications(Input):
    ids: list[LocalId] = Field(max_length=100)
    outputs: list[Annotated[str, Field(min_length=1, max_length=180)]] = Field(max_length=100)


def numbers(ids: list[str]) -> list[int]:
    if len(set(ids)) != len(ids) or any(int(value) > 2**63 - 1 for value in ids):
        raise HTTPException(422, "Use distinct positive registry identifiers.")
    return [int(value) for value in ids]


def router(context: ApplicationContext, reviews: Reviews) -> APIRouter:
    api = APIRouter()
    paths = context.paths

    @api.post("/bulk/preview")
    async def bulk(request: Bulk) -> AdminReview:
        ids = numbers(request.ids)
        checked: dict[int, str] = {}
        rows: list[dict[str, str]] = []
        async with (
            database_connection(database_dsn(paths.root)) as connection,
            connection.transaction(readonly=True),
        ):
            registry = await registry_id(connection)
            for identity in ids:
                record = await cleanup.current_record(connection, paths, identity)
                if record is None:
                    raise HTTPException(409, "Selection includes an unavailable archive.")
                checked[identity] = cleanup_plans.digest(record)
                rows.append(
                    {
                        "Local ID": str(identity),
                        "Status": str(record["status"]),
                        "Instrument": safe_text(str(record.get("scope_identifier")))[:100],
                    }
                )

        async def apply() -> AdminResult:
            outcomes: list[dict[str, str]] = []
            with WorkspaceOwnership(paths):
                async with database_connection(database_dsn(paths.root)) as connection:
                    if await registry_id(connection) != registry:
                        raise HTTPException(409, "Registry changed.")
                    for identity, digest in checked.items():
                        record = await cleanup.current_record(connection, paths, identity)
                        if not record or cleanup_plans.digest(record) != digest:
                            raise HTTPException(409, "Archive selection changed. Review again.")
                    for identity in ids:
                        result = await maintain(
                            connection,
                            root=paths.raw_dir,
                            reconcile=request.action == "reconcile",
                            limit=1,
                            archive_id=identity,
                        )
                        items = cast(list[dict[str, object]], result["outcomes"])
                        outcome = items[0] if items else {}
                        state = (
                            "Inconclusive"
                            if not outcome or "error" in outcome
                            else str(outcome.get("verification") or outcome.get("status"))
                        )
                        outcomes.append({"Local ID": str(identity), "Outcome": state})
            return AdminResult(message="Review each archive outcome.", rows=outcomes)

        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"{request.action} {len(ids)}",
                rows=rows,
                effect="Read selected archives and record verification status."
                if request.action == "verify"
                else "Reconcile selected reservations. Retain unverified partials.",
            ),
            apply,
        )

    @api.post("/cleanup/preview")
    async def preview(request: Cleanup) -> AdminReview:
        registry = await selected_registry_id(paths.root)
        operation = request.action
        if request.plan:
            if request.filters is not None or request.overlap:
                raise HTTPException(422, "Saved selections are immutable.")
            source = cleanup_plans.plan_directory(paths) / f"{operation}-{request.plan}.json"
            if (
                source.is_symlink()
                or not source.is_file()
                or source.stat().st_size > 16 * 1024 * 1024
            ):
                raise HTTPException(409, "Managed cleanup plan missing or too large.")
            source, plan = await asyncio.to_thread(
                cleanup_plans.load_plan, paths, source, operation
            )
        else:
            filters = request.filters or ArchiveSelection()
            allowed = {*cleanup.SELECTORS, "status", "raw_source_key"}
            if filters.model_fields_set - allowed:
                raise HTTPException(422, "Use exact cleanup selectors.")
            if operation == "prune" and filters.status is None:
                filters.status = "failed"
            with WorkspaceOwnership(paths):
                async with (
                    database_connection(database_dsn(paths.root)) as connection,
                    connection.transaction(readonly=True),
                ):
                    plan = await cleanup.preview(
                        connection,
                        paths,
                        filters,
                        operation,
                        overlap=request.overlap,
                        review_all=True,
                    )
                if len(plan.targets) > 1000:
                    raise HTTPException(422, "Narrow the selection to 1,000 archives or fewer.")
                source = await asyncio.to_thread(cleanup_plans.save_plan, paths, plan)
        if plan.registry_id != registry or len(plan.targets) > 1000:
            raise HTTPException(409, "Choose a plan in this registry with at most 1,000 archives.")

        async def apply() -> AdminResult:
            async with database_connection(database_dsn(paths.root)) as connection:
                receipt = await cleanup.apply(connection, paths, source, plan)
                return AdminResult(
                    message=f"Cleanup {receipt['status']}. Receipt {source.with_suffix('.apply.json').name}"
                )

        eligible = sum(item.state == "eligible" for item in plan.targets)
        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"{operation} {eligible}" if eligible else "",
                rows=[
                    {
                        "Local ID": str(item.local_id),
                        "State": item.state,
                        "Action": item.action,
                        "Bytes": str(item.reclaimable_bytes),
                        "Blockers": str(len(item.blockers)),
                    }
                    for item in plan.targets
                ],
                effect=f"{eligible} eligible archives. Cleanup permanently removes reviewed managed files or reservations. Blocked targets remain in place.",
                plan=plan.plan_id,
            ),
            apply,
        )

    @api.post("/publications/preview")
    async def publications(request: Publications) -> AdminReview:
        if not context.testing:
            raise HTTPException(403, "Publication deletion requires Testing.")
        ids = numbers(request.ids)
        if not (ids or request.outputs) or len(request.outputs) != len(set(request.outputs)):
            raise HTTPException(422, "Select distinct publication or conversion references.")
        registry = await selected_registry_id(paths.root)
        with WorkspaceOwnership(paths):
            report = await explicit_delete.preview(paths, ids, request.outputs, [], cascade=False)
            await asyncio.to_thread(deduplication.save_preview, paths, report)
        source = Path(str(report["report_path"]))

        async def apply() -> AdminResult:
            with WorkspaceOwnership(paths):
                plan = await asyncio.to_thread(deduplication.load_preview, paths, source)
                if plan["plan_digest"] != report["plan_digest"]:
                    raise HTTPException(409, "Deletion plan changed. Review again.")
                result = await explicit_delete.apply(paths, plan)
            return AdminResult(
                message=f"Publication deletion {result['status']}. Removed {result['physical_files_removed']} physical files."
            )

        rows = [
            {
                "Reference": str(
                    item["target"].get("output_ref") or item["target"]["publication_id"]
                ),
                "Kind": "Conversion" if item["target"].get("output_ref") else "Publication",
                "State": "Eligible" if item["review"] else "Blocked",
                "Blockers": str(len(item.get("blockers", []))),
            }
            for item in report["targets"]
        ]
        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"delete {len(rows)} outputs" if report["status"] == "ready" else "",
                rows=rows,
                effect="Retire these exact Testing outputs and permanently remove verified managed files. Dependencies and uncertain ownership block deletion. No cascade.",
            ),
            apply,
        )

    @api.get("/supersession")
    async def supersession(publication: LocalId) -> dict[str, str]:
        result = await deduplication.inspect_supersession(paths, numbers([publication])[0])
        return {
            key: str(value)
            for key, value in result.items()
            if key != "evidence" and value is not None
        }

    @api.post("/duplicates/preview")
    async def duplicates(request: Duplicates) -> AdminReview:
        registry = await selected_registry_id(paths.root)
        operation = request.operation
        with WorkspaceOwnership(paths):
            report = await deduplication.inventory(paths, operation, apply=False)
            await asyncio.to_thread(deduplication.save_preview, paths, report)
        source = Path(str(report["report_path"]))
        rows: list[dict[str, str]] = []
        for group in report["groups"]:
            removals = {item["publication_id"] for item in group["targets"] if item["review"]}
            for item in group["candidates"]:
                rows.append(
                    {
                        "Stage": group["operation"],
                        "Publication": str(item["publication_id"]),
                        "Canonical": str(group["canonical_publication_id"] or "—"),
                        "Match": group["classification"],
                        "Verification": item["verification"],
                        "Removal": "Eligible" if item["publication_id"] in removals else "Retain",
                    }
                )
        if len(rows) > 2000:
            raise HTTPException(422, "Choose a smaller stage for review.")

        async def apply() -> AdminResult:
            with WorkspaceOwnership(paths):
                plan = await asyncio.to_thread(deduplication.load_preview, paths, source)
                fresh = await deduplication.inventory(paths, operation, apply=False)
                if (
                    plan["plan_digest"] != report["plan_digest"]
                    or deduplication.report_digest(fresh) != plan["plan_digest"]
                ):
                    raise HTTPException(409, "Deduplication inputs changed. Review again.")
                result = await deduplication.apply_inventory(paths, operation, preview=plan)
            return AdminResult(
                message=f"Deduplication {result['status']}. Removed {result['physical_files_removed']} physical files."
            )

        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"deduplicate {operation}" if context.testing and rows else "",
                rows=rows,
                effect="Backfill verified work identities and retire proven duplicates, including previously approved interrupted retirements. Eligible physical files are permanently removed. Writes require Testing.",
            ),
            apply,
        )

    return api
