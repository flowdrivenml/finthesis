"""Bounded projections of registry-authorized history for Studio."""

import asyncio
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query

from forge.historical.archives.storage.files import disk
from forge.orchestration.registry import list_index, show_index
from forge.orchestration.run_diagnostics import DiagnosticReader
from forge.orchestration.runs import inspect_run_evidence
from forge.shared.errors import FinThesisError
from forge.shared.identity import parse_run_id
from forge.shared.paths import ProjectPaths
from forge.shared.presentation import runs
from forge.shared.presentation.run_diagnostics import explain
from forge.startup.context import ApplicationContext


async def indexed(paths: ProjectPaths, run_id: str) -> dict[str, Any]:
    try:
        if str(parse_run_id(run_id)) == run_id and (record := await show_index(paths, run_id)):
            return record
    except ValueError:
        pass
    raise HTTPException(404, "Run absent from this registry.")


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter()
    paths = context.paths
    environment = "testing" if context.testing else "production"

    @routes.get("/runs")
    async def inventory(
        limit: int = Query(30, ge=1, le=100),
        offset: int = Query(0, ge=0, le=100000),
        search: str = Query("", max_length=160),
        operation: str = Query("", max_length=32),
        status: str = Query("", max_length=32),
    ) -> dict[str, Any]:
        result = await list_index(
            paths,
            limit=limit,
            offset=offset,
            search=search,
            operation=operation or None,
            status=status or None,
        )
        items: list[dict[str, Any]] = []
        for record in result["runs"]:
            line = runs.run_line(record)
            items.append(
                {
                    "run_id": line.identity,
                    "operation": line.operation,
                    "action": line.action,
                    "recipe": line.recipe,
                    "status": line.status,
                    "started_at": record["started_at"],
                    "finished_at": record["finished_at"],
                    "elapsed": line.elapsed,
                    "liveness": line.liveness,
                    "outcome": line.outcome,
                }
            )
        return {"runs": items, "more": result["more"], "offset": offset}

    @routes.get("/runs/{run_id}")
    async def inspect(
        run_id: str,
        view: Literal["show", "logs", "report", "diagnostics"] = "show",
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        record = await indexed(paths, run_id)
        try:
            inspection = await inspect_run_evidence(
                paths,
                run_id,
                action="show" if view == "diagnostics" else view,
                limit=limit,
                human=True,
                editor_targets=view == "report",
            )
            if inspection.record is None:
                raise HTTPException(409, "Refresh to check the current registry entry.")
            if view == "logs":
                return asdict(await disk(runs.logs, inspection))
            if view == "report":
                return asdict(await disk(runs.report, inspection, paths.root, environment))
            if view == "show":
                return {
                    **asdict(runs.detail(inspection, paths.root, environment)),
                    "parent": record.get("parent_run_id"),
                }
            reader = await disk(DiagnosticReader, paths, inspection, purpose=environment)
            try:
                page = await reader.load()
                # Replay a bounded prefix. No file handles survive navigation and a
                # refresh always rechecks registry authority and retained evidence.
                loaded = list(page.entries)
                for _ in range(16):
                    if not page.more or len(loaded) >= limit:
                        break
                    page = await reader.load()
                    loaded.extend(page.entries)
                entries = [
                    {
                        "severity": item.severity,
                        "message": runs.safe_text(item.message)[:2048],
                        "stage": runs.safe_text(item.source.stage or item.source.operation),
                        "source": runs.safe_text(item.source.path.name),
                        "line": item.line,
                        "resolution": runs.safe_text(explain(item).resolution)[:1024],
                    }
                    for item in loaded[:limit]
                ]
                return {
                    "entries": entries,
                    "notices": [runs.safe_text(note) for note in page.notices],
                    "more": page.more or len(loaded) > limit,
                    "stages": [asdict(s) for s in page.stages],
                }
            finally:
                await asyncio.to_thread(reader.close)
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409, "Evidence unavailable or incomplete. Check the registry and retained files."
            ) from error

    return routes
