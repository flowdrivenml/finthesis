"""Registry-scoped retained runs, metadata repairs and exact run retirement."""

import asyncio
from dataclasses import asdict
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field

from forge.application.configuration import retained_pipeline_settings
from forge.orchestration import registry_maintenance, run_delete, run_visibility
from forge.orchestration.inspection import read_logs, read_managed_report
from forge.orchestration.registry import connection_for, show_index
from forge.orchestration.runs import RunInspection, inspect_run_evidence, safe_reference
from forge.shared.database.connection import database_purpose, selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation import runs
from forge.shared.presentation.redaction import sensitive_field
from forge.startup.context import ApplicationContext
from forge.storage.cleanup_plans import digest
from forge.studio.admin_reviews import AdminResult, AdminReview, Input, Reviews


class Retire(Input):
    runs: list[str] = Field(default_factory=list, max_length=100)
    children: bool = False
    history_only: bool = True
    plan: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class Repair(Input):
    action: Literal["index", "reconcile"]
    offset: int = Field(default=0, ge=0, le=100000)
    run: str | None = Field(default=None, max_length=160)


def visible(request: Repair, result: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for item in result["outcomes"]:
        status = item["status"]
        if request.action == "index" and status not in {
            "eligible",
            "indexed",
            "running_liveness_unknown",
            "missing_or_invalid_timing",
            "conflict",
        }:
            continue
        if status == "unindexed_local_evidence_requires_review":
            continue  # No evidence binding this candidate to our registry.
        rows.append(
            {"Run": item["run_id"], "Status": status, "Attempt": item.get("attempt_id", "")}
        )
    return rows


def fields(value: object, depth: int = 0) -> object:
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        return {
            key: fields(entry, depth + 1)
            for key, entry in cast(dict[str, object], value).items()
            if key != "Path" and not sensitive_field(key)
        }
    if isinstance(value, str):
        return (
            runs.safe_text(value)[:256]
            if "/" not in value and "\\" not in value
            else "Configured location"
        )
    if value is None or isinstance(value, bool):
        return value
    return str(value)[:256]


def router(context: ApplicationContext, reviews: Reviews) -> APIRouter:
    api = APIRouter()
    paths = context.paths

    async def additional(result: dict[str, Any], registry: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for item in result["outcomes"]:
            if item["status"] != "canonical_run":
                continue
            name = str(item["run_id"])
            try:
                data = await asyncio.to_thread(read_managed_report, paths.runs_dir, name)
            except (FinThesisError, OSError, ValueError):
                continue
            if (
                data.get("registry_id") == registry
                and data.get("environment") == database_purpose()
                and data.get("run_id", name) == name
                and await show_index(paths, name) is None
            ):
                rows.append({"Run": name, "Status": "unindexed · inspect only", "Attempt": ""})
        return rows

    @api.get("/retained")
    async def evidence(
        run: str = Query(max_length=160), view: Literal["report", "logs", "settings"] = "report"
    ) -> dict[str, Any]:
        registry = await selected_registry_id(paths.root)
        name, legacy = safe_reference(run)
        unindexed = not legacy and await show_index(paths, name) is None
        if unindexed:
            async with connection_for(paths) as (connection, _):
                if await run_visibility.marker(
                    connection, name, include_alias=True, runs_root=paths.runs_dir
                ):
                    raise HTTPException(404, "Run history removed.")
            data = await asyncio.to_thread(read_managed_report, paths.runs_dir, name)
            report = RunInspection(name, data, None)
        else:
            report = await inspect_run_evidence(paths, run, action="report", limit=100, human=True)
            data = report.evidence
        if (
            data.get("registry_id") != registry
            or data.get("environment") != database_purpose()
            or data.get("run_id", run) != run
            or report.removal
        ):
            raise HTTPException(404, "No retained report verified for this registry.")
        if view == "settings":
            snapshot = await asyncio.to_thread(retained_pipeline_settings, context, run, registry)
            return {"settings": fields(snapshot["Runtime snapshots"])}
        if view == "logs":
            logs = (
                RunInspection(
                    name, await asyncio.to_thread(read_logs, paths.runs_dir, name, 100), None
                )
                if unindexed
                else await inspect_run_evidence(paths, run, action="logs", limit=100, human=True)
            )
            return asdict(await asyncio.to_thread(runs.logs, logs))
        return asdict(await asyncio.to_thread(runs.report, report, paths.root, database_purpose()))

    @api.post("/repair/preview")
    async def repair(request: Repair) -> AdminReview:
        registry = await selected_registry_id(paths.root)
        if request.run and request.action != "reconcile":
            raise HTTPException(422, "Exact run selection requires reconciliation.")

        async def collect(apply: bool) -> dict[str, Any]:
            if request.action == "index":
                return await registry_maintenance.index_legacy(
                    paths, limit=50, offset=request.offset, apply=apply
                )
            return await registry_maintenance.reconcile(
                paths, limit=50, offset=request.offset, apply=apply, run_id=request.run
            )

        result = await collect(False)
        rows = visible(request, result)
        if request.action == "index":
            rows.extend(await additional(result, registry))
        count = sum(row["Status"] in {"eligible", "retained_outcome"} for row in rows)

        async def apply() -> AdminResult:
            with WorkspaceOwnership(paths):
                if digest(await collect(False)) != digest(result):
                    raise HTTPException(409, "Registry evidence changed. Review again.")
                updated = await collect(True)
            return AdminResult(
                message="Review the registry outcomes.", rows=visible(request, updated)
            )

        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"{request.action} {count}" if count and context.testing else "",
                effect=f"{count} eligible changes. "
                + (
                    "Register verified retained evidence."
                    if request.action == "index"
                    else "Repair metadata from verified retained attempts."
                )
                + " Writes require Testing. Only records verified in this registry are shown.",
                rows=rows,
            ),
            apply,
        )

    @api.post("/retire/preview")
    async def retire(request: Retire) -> AdminReview:
        if not context.testing:
            raise HTTPException(403, "Run deletion requires Testing.")
        registry = await selected_registry_id(paths.root)
        if request.plan:
            if request.model_fields_set != {"plan"}:
                raise HTTPException(422, "Saved selections are immutable.")
            source = run_visibility.cleanup_directory(paths) / f"delete-{request.plan}.json"
        else:
            if not request.runs:
                raise HTTPException(422, "Select at least one run.")
            result = await run_delete.preview(
                paths, request.runs, children=request.children, history_only=request.history_only
            )
            source = (
                run_visibility.cleanup_directory(paths)
                / f"delete-{str(result['plan_id']).replace('-', '')}.json"
            )
        plan, original = await asyncio.to_thread(run_delete.load, paths, source)
        if plan.registry_id != registry:
            raise HTTPException(409, "Plan belongs to another registry.")

        async def apply() -> AdminResult:
            _, current = await asyncio.to_thread(run_delete.load, paths, source)
            if current != original:
                raise HTTPException(409, "Plan changed. Review again.")
            receipt = await run_delete.apply(paths, source)
            return AdminResult(
                message=f"Run deletion {receipt['status']}. Review plan {plan.plan_id.hex} for the selection."
            )

        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"delete {len(plan.targets)} runs" if not plan.blockers else "",
                rows=[
                    {
                        "Run": item.run_id,
                        "Operation": item.operation,
                        "State": item.status,
                        "Bytes": str(item.bytes),
                        "Blockers": str(len(item.blockers)),
                    }
                    for item in plan.targets
                ],
                effect="Retire the selected Testing history. "
                + (
                    "Physical evidence remains in place."
                    if plan.mode == "history_only"
                    else "Permanently remove eligible owned physical evidence too."
                )
                + (" Resolve blockers first." if plan.blockers else ""),
                plan=plan.plan_id.hex,
            ),
            apply,
        )

    return api
