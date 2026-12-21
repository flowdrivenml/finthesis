"""One backend-owned workflow queue per Studio application."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic
from typing import Any, Literal, cast
from uuid import uuid4
from weakref import WeakSet

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from forge.historical.archives.progress import ProgressSnapshot
from forge.historical.archives.storage.files import disk
from forge.historical.conversion import recipes as conversion
from forge.historical.conversion.evidence import inspect_publication_source
from forge.historical.pipelines import service as pipeline
from forge.historical.pipelines.progress import PipelineSnapshot
from forge.orchestration.inspection import MANAGED_RUN
from forge.orchestration.registry import Execution, execution_started, rows
from forge.shared.database.connection import selected_registry_id
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.redaction import sensitive_field
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import (
    inventory,
    operation_runs,
    workflow_composer,
    workflow_export,
    workflow_library,
)
from forge.studio import operation_recipes as recipes
from forge.tui.actions import BY_KEY, WORKFLOW_CONTROLS, Values
from forge.tui.controller import Controller, Operation
from forge.tui.services import execute
from forge.tui.workflows import Edit as EditorCallback
from forge.tui.workflows import Progress, workflow

_controllers: WeakSet[Controller] = WeakSet()


def active() -> bool:
    return any(item.active() for item in _controllers)


async def shutdown(context: ApplicationContext | None = None) -> None:
    await asyncio.gather(
        *(
            owner.cancel()
            for owner in list(_controllers)
            if (context is None or owner.context is context) and owner.active()
        )
    )


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    family: recipes.Family
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")
    action: Literal[
        "validate",
        "plan",
        "map",
        "download",
        "prepare",
        "run",
        "resume",
        "register",
        "execute",
        "inspect",
    ]
    version: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")
    stop_after_prepare: bool = False
    verify_local: bool = False
    refresh: bool = False
    allow_partial: bool = False
    dry_run: bool = False
    limit: int | None = Field(default=None, ge=1, le=10000)
    rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class ConversionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")
    kind: Literal["merge", "normalize", "acquisition", "publication"]
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")
    version: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")
    target: str = Field(pattern=r"^[A-Z0-9]{1,32}$")


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    review: str = Field(pattern=r"^[a-f0-9]{32}$")


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(max_length=recipes.MAX_BYTES, min_length=1)
    changes: dict[str, str] = Field(max_length=48)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str = Field(pattern=r"^([a-f0-9]{64})?$")
    text: str = Field(max_length=recipes.MAX_BYTES, min_length=1)


@dataclass
class Review:
    request: Request
    key: str
    registry: str
    path: Path
    digest: str
    expires: float
    operation_id: str | None = None


async def no_editor(_path: Path) -> None:
    raise ValueError("This operation needs the local editor.")


def compact(value: object, context: ApplicationContext, depth: int = 0) -> object:
    """Bound the preview, preserving exact numeric values and redacting retained data."""
    if depth >= 5:
        return "…"
    if isinstance(value, dict):
        fields = cast(dict[str, object], value)
        output = {
            key: compact(item, context, depth + 1)
            for key, item in list(fields.items())[:24]
            if not sensitive_field(key)
            and key
            not in {
                "settings",
                "http",
                "environment_variables",
                "config",
                "configuration",
                "recipe",
                "headers",
            }
        }
        if len(fields) > 24:
            output["more_fields"] = True
        return output
    if isinstance(value, (list, tuple)):
        items = cast(list[object], value)
        return [compact(x, context, depth + 1) for x in items[:8]] + (
            ["…"] if len(items) > 8 else []
        )
    if value is None or isinstance(value, bool):
        return value
    return (
        safe_text(str(value))
        .replace(str(context.paths.data_root), "<data>")
        .replace(str(context.paths.root), "<workspace>")[:512]
    )


def snapshot(
    op: Operation, context: ApplicationContext, *, summary: bool = False
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "id": op.id,
        "state": op.state,
        "action": op.title,
        "reference": op.reference,
        "run_id": op.run_id,
        "active": op.finished_at is None and op.state in ("running", "interrupting"),
        "started_at": op.started_at,
        "finished_at": op.finished_at,
        "environment": op.environment,
    }
    if not summary:
        progress = op.snapshot()
        if isinstance(progress, (PipelineSnapshot, ProgressSnapshot)):
            progress = asdict(progress)
        info.update(
            error=compact(op.error, context),
            progress=compact(progress, context),
            events=compact(op.events[-8:], context),
            result=compact(op.result, context),
        )
    return info


def prepared_source(
    context: ApplicationContext, family: recipes.Family, record: dict[str, Any]
) -> Path:
    """Resolve an exact preparation from this registry, never a browser-supplied path."""
    filename = {
        "normalize": "normalize-batch.json",
        "merge": "merge-job.json",
        "convert": "convert.json",
    }[family]
    candidates = {
        Path(str(row["reference"]))
        for row in rows(record.get("resources"))
        if row.get("kind") == ("prepared_batch" if family == "normalize" else "prepared_job")
        and Path(str(row["reference"])).name == filename
    }
    if record.get("resources_truncated") or record["action"] != "prepare" or len(candidates) != 1:
        raise HTTPException(409, "Choose a standalone preparation with one retained input.")
    source = candidates.pop()
    folder = source.parent.name
    managed = (
        re.fullmatch(r"normalize-[a-f0-9]{20}(?:-[0-9]+)?", folder)
        if family == "normalize"
        else MANAGED_RUN.fullmatch(folder) and folder.startswith(family + "-prepare-")
    )
    if not managed or source.parent.parent != context.paths.runs_dir:
        raise HTTPException(409, "Preparation lies outside the managed runs directory.")
    return source


async def resolve(context: ApplicationContext, request: Request) -> tuple[str, recipes.Source]:
    family = request.family
    paths = context.paths
    action = request.action
    name = request.reference
    if request.stop_after_prepare and (family, action) != ("pipeline", "run"):
        raise HTTPException(422, "Stop after preparation applies only to a pipeline run.")
    if request.verify_local and (family, action) != ("acquisition", "plan"):
        raise HTTPException(422, "Local verification requires an acquisition plan.")
    if request.refresh and (family != "acquisition" or action not in ("map", "download")):
        raise HTTPException(422, "Refresh requires acquisition mapping or download.")
    if request.limit is not None and (family, action) != ("acquisition", "plan"):
        raise HTTPException(422, "Set a result limit when planning acquisition.")
    if request.rate is not None and (family != "acquisition" or action not in ("map", "download")):
        raise HTTPException(422, "Set requests per second when mapping or downloading.")
    if request.allow_partial and (family != "normalize" or action not in ("run", "execute")):
        raise HTTPException(422, "Partial registration applies only to normalization execution.")
    if request.dry_run and (family not in {"normalize", "merge", "convert"} or action != "prepare"):
        raise HTTPException(422, "Preview applies only to preparation.")
    if action in ("resume", "register", "execute"):
        record = await operation_runs.indexed(paths, name)
        if record["operation"] != family or record["status"] == "running":
            raise HTTPException(409, "Choose the run in its original workflow.")
        if action == "execute" and family in {"normalize", "merge", "convert"}:
            source = prepared_source(context, family, record)
        elif action == "resume" and family == "pipeline":
            run = await disk(pipeline.resume, context, name)
            source = run.artifacts.report
        elif action == "register" and family in {"normalize", "merge"}:
            if record.get("resources_truncated"):
                raise HTTPException(409, "Inspect the complete execution history before recovery.")
            ids = {
                str(item["reference"])
                for item in rows(record.get("resources"))
                if item.get("kind") == "engine_execution"
                and MANAGED_RUN.fullmatch(str(item["reference"]))
                and str(item["reference"]).startswith(family + "-execute-")
            }
            if len(ids) != 1:
                raise HTTPException(
                    409, "Open the retained run to resolve its exact execution intent."
                )
            source = paths.runs_dir / ids.pop() / "execution-intent.json"
        else:
            raise HTTPException(422, "Recovery is unavailable for this workflow.")

        def read() -> bytes:
            if (
                source.resolve() != source
                or not source.is_file()
                or source.stat().st_size > 4 * 1024 * 1024
            ):
                raise HTTPException(
                    409, "Retained evidence is unavailable or outside preview limits."
                )
            return source.read_bytes()

        key = family + " run" if action == "execute" else f"{family} {action}"
        return key, recipes.Source(source, await disk(read))
    prefix = recipes.FAMILIES[family][1]
    if action not in WORKFLOW_CONTROLS[prefix]:
        raise HTTPException(422, "Unsupported workflow action.")
    selected = await disk(recipes.read_source, paths, family, name)
    await disk(recipes.check_bounds, selected.submitted.decode())
    if selected.digest != request.version:
        raise HTTPException(409, "The recipe changed. Reload and review it again.")
    if family in {"normalize", "merge", "convert"} and await disk(Path(name).is_file):
        raise HTTPException(409, "The recipe name collides with a local file.")
    return f"{prefix} {action}", selected


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter()
    routes.include_router(operation_runs.router(context))
    routes.include_router(workflow_library.router(context))
    routes.include_router(workflow_composer.router(context))
    routes.include_router(workflow_export.router(context))

    async def dispatch(
        key: str, values: Values, ctx: ApplicationContext, progress: Progress, edit: EditorCallback
    ) -> object:
        action = execute if key.startswith("markets ") else workflow
        return await action(key, values, ctx, progress, edit)

    owner = Controller(context, no_editor, invoke=dispatch)
    routes.include_router(inventory.router(context, owner))
    _controllers.add(owner)
    reviews: dict[str, Review] = {}

    def history() -> list[Operation]:
        return ([owner.current] if owner.current and owner.active() else []) + owner.history[::-1]

    def find(operation_id: str) -> Operation:
        for item in history():
            if item.id == operation_id:
                return item
        raise HTTPException(404, "Operation expired. Open the retained run from Runs.")

    @routes.get("/operations/pipelines/{run_id}/status")
    async def pipeline_status(run_id: str) -> dict[str, object]:
        record = await operation_runs.indexed(context.paths, run_id)
        if record["operation"] != "pipeline":
            raise HTTPException(422, "Select a pipeline run.")
        report = await disk(pipeline.status, context.paths, run_id)
        if report.get("run_id") != run_id:
            raise HTTPException(409, "Retained report identity changed.")
        return {
            "stages": compact(report.get("stages"), context),
            "state": compact(report.get("state"), context),
            "index": await pipeline.execution_index(context.paths, report),
        }

    @routes.get("/workflows")
    async def recipe_inventory() -> list[dict[str, object]]:
        return await disk(recipes.inventory, context.paths)

    @routes.get("/workflows/{family}/{name}")
    async def source(family: recipes.Family, name: str) -> dict[str, str]:
        result = await disk(recipes.read_source, context.paths, family, name)
        return {"text": result.submitted.decode(), "version": result.digest}

    @routes.post("/workflows/convert/create")
    async def create_conversion(body: ConversionDraft) -> dict[str, str]:
        paths = context.paths
        ref = body.reference
        with WorkspaceOwnership(paths):
            await disk(recipes.read_source, paths, "convert", body.name, create=True)
            source: conversion.Source | conversion.PublicationSource
            if body.kind == "publication":
                if not ref.isdecimal() or ref.startswith("0") or int(ref) >= 2**63 or body.version:
                    raise HTTPException(422, "Choose an exact merged registry publication ID.")
                source = await inspect_publication_source(paths, int(ref))
                interval = source.interval
            else:
                selected = await disk(recipes.read_source, paths, body.kind, ref)
                loaded = await disk(conversion.load_source, paths, body.kind, ref)
                source = loaded.declaration
                if (
                    selected.digest != body.version
                    or source.sha256 != body.version
                    or source.path != str(selected.path)
                ):
                    raise HTTPException(409, "Upstream recipe changed. Review the current source.")
                interval = loaded.interval
            await disk(conversion.create_bound, paths, body.name, source, interval, body.target)
        return {"name": body.name}

    @routes.post("/workflows/form")
    async def form(body: Form) -> dict[str, object]:
        return await disk(recipes.form, body.text, body.changes)

    @routes.post("/workflows/{family}/{name}/save")
    async def save(family: recipes.Family, name: str, edit: Edit) -> dict[str, str]:
        def apply() -> dict[str, str]:
            with WorkspaceOwnership(context.paths):
                return recipes.save(context.paths, family, name, edit.version, edit.text)

        return await disk(apply)

    @routes.post("/workflows/review")
    async def review(request: Request) -> dict[str, str]:
        registry = await selected_registry_id(context.paths.root)
        key, source = await resolve(context, request)
        for token, item in list(reviews.items()):
            if item.expires < monotonic():
                del reviews[token]
        if len(reviews) >= 64:
            del reviews[next(iter(reviews))]
        token = uuid4().hex
        reviews[token] = Review(
            request, key, registry, source.path, source.digest, monotonic() + 600
        )
        return {
            "review": token,
            "action": key,
            "registry": registry,
            "version": source.digest,
            "reference": request.reference,
            "effect": BY_KEY[key].effect,
            "environment": "testing" if context.testing else "production",
        }

    @routes.post("/workflows/confirm")
    async def confirm(body: Confirmation) -> dict[str, Any]:
        entry = reviews.get(body.review)
        if not entry or entry.expires < monotonic():
            raise HTTPException(409, "Review expired. Review the action again.")
        if entry.operation_id:
            return snapshot(find(entry.operation_id), context)
        if entry.registry != await selected_registry_id(context.paths.root):
            raise HTTPException(409, "The reviewed registry changed.")
        request = entry.request
        key, current = await resolve(context, request)
        if current.path != entry.path or current.digest != entry.digest or key != entry.key:
            raise HTTPException(409, "Input changed. Review it again.")
        # No suspension from the final duplicate check through task publication.
        if entry.operation_id:
            return snapshot(find(entry.operation_id), context)
        if owner.active():
            raise HTTPException(409, "Another operation is active. Wait for cleanup in Runs.")
        values: Values = {
            "reference": str(current.path)
            if request.action in ("execute", "register")
            else request.reference,
            "refresh": request.refresh,
            "allow_partial": request.allow_partial,
            "dry_run": request.dry_run,
            "limit": request.limit or 100,
            "rate": request.rate or "",
            "verify_local": request.verify_local,
            "stop_after": "normalize.prepare" if request.stop_after_prepare else "",
        }
        owner.registry_identity = entry.registry

        def started(execution: Execution) -> None:
            if owner.current is not None:
                owner.current.run_id = execution.id

        observer = execution_started.set(started)
        try:
            owner.launch(BY_KEY[key], values, reviewed=(current.path, current.submitted))
        finally:
            execution_started.reset(observer)
        operation = owner.current
        assert operation is not None
        operation.reference = request.reference
        entry.operation_id = operation.id
        return snapshot(operation, context)

    @routes.get("/operations")
    async def operations() -> dict[str, Any]:
        return {"operations": [snapshot(item, context, summary=True) for item in history()]}

    @routes.get("/operations/{operation_id}")
    async def operation(operation_id: str) -> dict[str, Any]:
        return snapshot(find(operation_id), context)

    @routes.post("/operations/{operation_id}/cancel")
    async def cancel(operation_id: str) -> dict[str, Any]:
        item = find(operation_id)
        if item is owner.current and owner.active():
            await owner.cancel()
        return snapshot(item, context)

    @routes.get("/operations/{operation_id}/events")
    async def events(
        operation_id: str, after: int = Query(0, ge=0, le=2**53 - 1)
    ) -> StreamingResponse:
        item = find(operation_id)

        async def stream() -> AsyncIterator[str]:
            sequence = after
            while True:
                data = snapshot(item, context)
                sequence += 1
                yield f"id: {sequence}\ndata: {json.dumps(data)}\n\n"
                if not data["active"]:
                    return
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream")

    return routes
