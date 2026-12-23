"""One backend-owned workflow queue per Studio application."""

import asyncio
import json
import re
import tomllib
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import Any, Literal, cast
from uuid import uuid4
from weakref import WeakSet

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from forge.application.actions import BY_KEY, WORKFLOW_CONTROLS, Values
from forge.application.controller import Controller, Operation, document
from forge.application.services import execute
from forge.application.workflows import Progress
from forge.features import workloads
from forge.historical.archives.progress import ProgressSnapshot
from forge.historical.archives.storage.files import disk
from forge.historical.authoring import RecipeBusyError
from forge.historical.conversion import recipes as conversion
from forge.historical.conversion.evidence import inspect_publication_source
from forge.historical.engine import monitor
from forge.historical.engine.process import Shutdown
from forge.historical.pipelines import service as pipeline
from forge.historical.pipelines.progress import PipelineSnapshot
from forge.markets.progress import CollectionProgress
from forge.orchestration.inspection import MANAGED_RUN
from forge.orchestration.registry import (
    Execution,
    execution_started,
    registration_summary,
    rows,
    status_of,
)
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.presentation.redaction import sensitive_field
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import (
    administration,
    inventory,
    monitor_preferences,
    operation_runs,
    workflow_composer,
    workflow_export,
    workflow_library,
)
from forge.studio import operation_recipes as recipes

_controllers: WeakSet[Controller] = WeakSet()


def active() -> bool:
    return any(item.active() for item in _controllers)


async def shutdown(context: ApplicationContext | None = None) -> None:
    owners = [item for item in list(_controllers) if context is None or item.context is context]
    await asyncio.gather(*(owner.cancel() for owner in owners if owner.active()))
    keys = {item.id for owner in owners for item in owner.history}
    keys.update(owner.current.id for owner in owners if owner.current)
    monitor.shutdown(keys)


class Request(workflow_export.Options):
    family: recipes.Family
    reference: workflow_library.Name
    version: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")

    @property
    def monitorable(self) -> bool:
        return (
            self.family in {"normalize", "merge", "convert", "pipeline"}
            and self.action in {"run", "execute", "resume"}
            and not self.stop_after_prepare
        )


class ConversionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")
    kind: Literal["merge", "normalize", "acquisition", "publication"]
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")
    version: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")
    target: str = Field(pattern=r"^[A-Z0-9]{1,32}$")


class Confirmation(monitor_preferences.MonitorPreferences):
    review: str = Field(pattern=r"^[a-f0-9]{32}$")
    browser: bool = False


class AppendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    exchange: str = Field(max_length=32, pattern=r"^[a-z][a-z0-9_]*$")
    instrument_type: Literal["spot", "perpetual", "future", "option"]
    market_category: Literal["spot", "linear", "inverse", "option"]
    identifier: str = Field(max_length=128, min_length=1)
    data_type: Literal["trades", "order_book_l2"] = "trades"


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(max_length=recipes.MAX_BYTES, min_length=1)
    changes: dict[str, str] = Field(max_length=48)
    append: AppendRequest | list[AppendRequest] | None = None
    remove: list[int] | None = None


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


def acquisition_view(snapshot: ProgressSnapshot, context: ApplicationContext) -> dict[str, object]:
    """Explicit acquisition counters; physical files and discovery requests stay separate."""

    def text(value: str) -> object:
        return compact(value, context)

    files, requests = snapshot.files, snapshot.requests
    total = max(snapshot.known_total, files.queued)

    def activities(items: tuple[tuple[int, str, str], ...]) -> list[dict[str, object]]:
        return [
            {"identity": text(identity), "activity": text(activity)}
            for _, identity, activity in items[:16]
        ]

    return {
        "files": {
            "resolved": files.resolved,
            "total": total,
            "remaining": max(0, total - files.resolved),
            "downloaded": files.completed,
            "reused": files.reused,
            "failed": files.failed,
            "cancelled": files.cancelled,
        },
        "requests": {**asdict(requests), "total": snapshot.total_requests},
        "provisional": snapshot.provisional,
        "finished": snapshot.finished,
        "current": text(snapshot.current),
        "activity": text(snapshot.activity),
        "active": activities(snapshot.active),
        "discovering": activities(snapshot.active_requests),
        "recent": [text(line) for line in snapshot.recent],
        "failures": [text(line) for line in snapshot.failures],
    }


def progress_view(progress: object, context: ApplicationContext) -> object:
    if isinstance(progress, ProgressSnapshot):
        return {"acquisition": acquisition_view(progress, context)}
    if isinstance(progress, PipelineSnapshot):
        view = cast(
            dict[str, object], compact(asdict(replace(progress, acquisition=None)), context)
        )
        if progress.acquisition is not None:
            view["acquisition"] = acquisition_view(progress.acquisition, context)
        return view
    if isinstance(progress, CollectionProgress):
        progress = asdict(progress)
    return compact(progress, context)


def details(op: Operation, context: ApplicationContext, *, summary: bool = False) -> dict[str, Any]:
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
        if receipts := registration_summary(document(op.result)):
            info["registrations"] = compact(receipts, context)
        info.update(
            error=compact(op.error, context),
            progress=progress_view(op.snapshot(), context),
            # The whole retained window: list compaction would drop the newest entries.
            events=[[when, compact(phase, context)] for when, phase in op.events],
            event_total=op.recorded,
            result=compact(op.result, context),
        )
    return info


def recipe_interval(submitted: bytes) -> list[str] | None:
    """The submitted UTC interval, for acquisition and pipeline recipes."""
    try:
        interval: object = tomllib.loads(submitted.decode()).get("interval")
    except (UnicodeError, ValueError):
        return None
    if not isinstance(interval, dict):
        return None
    table = cast(dict[str, object], interval)
    start, end = table.get("start"), table.get("end")
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        return None
    return [start.isoformat(), end.isoformat()]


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
    request.validate_for(family)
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


def valid_frame(value: object) -> bool:
    """Check one native frame's version, dimensions, palette bounds and symbols."""
    if not isinstance(value, dict):
        return False
    data = cast(dict[str, object], value)
    width, height = data.get("width"), data.get("height")
    palette, indices = data.get("palette"), data.get("indices")
    if (
        data.get("version") != 1
        or not isinstance(width, int)
        or not isinstance(height, int)
        or not 1 <= width <= 240
        or not 1 <= height <= 80
        or not isinstance(palette, list)
        or not isinstance(indices, list)
    ):
        return False
    cells = cast(list[object], palette)
    positions = cast(list[object], indices)
    if len(positions) != width * height or any(
        not isinstance(i, int) or not 0 <= i < len(cells) for i in positions
    ):
        return False
    for cell in cells:
        if not isinstance(cell, dict):
            return False
        symbol = cast(dict[str, object], cell).get("symbol")
        if symbol is None:
            continue
        if not isinstance(symbol, str) or len(symbol) > 64:
            return False
        if any(
            ord(c) < 32 or "\u202a" <= c <= "\u202e" or "\u2066" <= c <= "\u2069" for c in symbol
        ):
            return False
    return True


def router(context: ApplicationContext, controller: Controller | None = None) -> APIRouter:
    routes = APIRouter()
    routes.include_router(operation_runs.router(context))
    routes.include_router(workflow_library.router(context))
    routes.include_router(workflow_composer.router(context))
    routes.include_router(workflow_export.router(context))

    routes.include_router(monitor_preferences.router(context))
    viewers: dict[str, monitor_preferences.MonitorPreferences | monitor.Session] = {}

    def snapshot(
        op: Operation, ctx: ApplicationContext, *, summary: bool = False
    ) -> dict[str, Any]:
        viewer = viewers.get(op.id)
        return {
            **details(op, ctx, summary=summary),
            **identities.get(op.id, {}),
            "monitored": viewer is not None,
            "monitor_warning": viewer.warning if isinstance(viewer, monitor.Session) else "",
        }

    owner = controller or Controller(context)

    async def invoke(
        key: str, values: Values, ctx: ApplicationContext, progress: Progress
    ) -> object:
        op = owner.current
        settings = viewers.get(op.id) if op else None
        if not op or not isinstance(settings, Confirmation):
            return await execute(key, values, ctx, progress)
        label = f"{op.environment} · {key} · {op.reference} · {op.id[:8]}"
        async with monitor.observe(
            ctx.paths,
            label,
            "browser" if settings.browser else "terminal",
            terminal=settings.terminal,
            hold=settings.hold,
            key=op.id,
        ) as session:
            if session:
                viewers[op.id] = session
            result = await execute(key, values, ctx, progress)
            if session:
                state = status_of(document(result), key.split()[-1])
                session.finish(state == "completed", state)
            return result

    owner.invoke = invoke
    routes.include_router(inventory.router(context, owner))
    routes.include_router(administration.router(context, owner))
    _controllers.add(owner)
    reviews: dict[str, Review] = {}
    # Which recipe revision each operation runs; the browser never decides this.
    identities: dict[str, dict[str, object]] = {}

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
        return await disk(recipes.form, body.text, body.changes, body.append, body.remove)

    @routes.post("/workflows/{family}/{name}/save")
    async def save(family: recipes.Family, name: str, edit: Edit) -> dict[str, str]:
        try:
            return await disk(recipes.save, context.paths, family, name, edit.version, edit.text)
        except RecipeBusyError as error:
            operation = owner.current
            prefix = recipes.FAMILIES[family][1]
            if (
                owner.active()
                and operation is not None
                and operation.reference == name
                and operation.title.startswith(prefix + " ")
            ):
                detail = (
                    f"Cannot save {name}: {operation.title} operation {operation.id[:8]} "
                    "is using this recipe snapshot. Wait for it to finish and retry."
                )
            else:
                detail = str(error)
            raise HTTPException(409, detail) from error
        except FinThesisError as error:
            raise HTTPException(409, str(error)) from error

    @routes.post("/workflows/review")
    async def review(request: Request) -> dict[str, str | bool]:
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
            "monitorable": request.monitorable,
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
        if (body.monitor or body.browser) and not request.monitorable:
            raise HTTPException(422, "Monitoring requires a computational workflow execution.")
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
        recipe_lock = (
            current.path if request.action not in {"resume", "register", "execute"} else None
        )
        try:
            owner.launch(
                BY_KEY[key],
                values,
                reviewed=(current.path, current.submitted),
                recipe_lock=recipe_lock,
            )
        finally:
            execution_started.reset(observer)
        operation = owner.current
        assert operation is not None
        operation.reference = request.reference
        entry.operation_id = operation.id
        retained = {item.id for item in history()}
        for expired in identities.keys() - retained:
            del identities[expired]
        identities[operation.id] = {
            "family": request.family,
            "version": current.digest,
            "monitorable": request.monitorable,
            "interval": recipe_interval(current.submitted),
        }
        # The controller schedules execution on the next event loop turn. Keep
        # display preferences outside reviewed inputs, fingerprints and reports.
        if body.monitor or body.browser:
            retained = {item.id for item in history()}
            expired_ids = viewers.keys() - retained
            monitor.shutdown(expired_ids)
            for expired in expired_ids:
                del viewers[expired]
            viewers[operation.id] = body
        return snapshot(operation, context)

    @routes.get("/operations")
    async def operations() -> dict[str, Any]:
        return {"operations": [snapshot(item, context, summary=True) for item in history()]}

    @routes.get("/operations/{operation_id}")
    async def operation(operation_id: str) -> dict[str, Any]:
        return snapshot(find(operation_id), context)

    @routes.post("/operations/{operation_id}/navigation")
    async def navigation(operation_id: str, body: dict[str, Any]) -> dict[str, bool]:
        """Forward one whitelisted native navigation event to the running Engine."""
        op = find(operation_id)
        if op.finished_at is not None or op.state not in ("running", "interrupting"):
            raise HTTPException(409, "Navigation requires an active operation.")
        session = monitor.session_for(operation_id)
        if session is None or session.directory is None or not session.browser:
            raise HTTPException(404, "No native Engine session is available.")
        action = body.get("action")
        if not isinstance(action, str) or action not in monitor.Session.NAVIGATION_CODES:
            raise HTTPException(422, "Unsupported navigation action.")
        try:
            frame = json.loads((session.directory / "frame.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HTTPException(409, "No native Engine frame is available yet.") from None
        engine = cast(dict[str, object], frame).get("engine") if isinstance(frame, dict) else None
        if not isinstance(engine, int) or engine <= 0:
            raise HTTPException(409, "Native Engine identity is unavailable.")
        if not session.navigate(action, engine):
            raise HTTPException(503, "Could not forward navigation to the Engine.")
        return {"accepted": True}

    @routes.get("/operations/{operation_id}/frame")
    async def frame(
        operation_id: str,
        width: int | None = Query(default=None, ge=80, le=240),
        height: int | None = Query(default=None, ge=22, le=80),
    ) -> dict[str, Any]:
        """Latest native Engine frame for one owned operation, or 404.

        The browser never sees the monitor directory. Frames are validated
        against the native protocol (version, dimensions, palette bounds,
        printable symbols) before delivery.
        """
        find(operation_id)
        session = monitor.session_for(operation_id)
        if session is None or session.directory is None:
            raise HTTPException(404, "No native Engine frame is available.")
        directory = session.directory
        if width and height:
            try:
                (directory / "size").write_text(f"{width} {height}", encoding="utf-8")
            except OSError:
                pass
        try:
            raw = (directory / "frame.json").read_bytes()
        except OSError:
            raise HTTPException(404, "No native Engine frame is available.") from None
        if len(raw) > 4 * 1024 * 1024:
            raise HTTPException(422, "Native Engine frame exceeds the size limit.")
        try:
            data = json.loads(raw)
        except ValueError:
            raise HTTPException(422, "Native Engine frame is malformed.") from None
        if not valid_frame(data):
            raise HTTPException(422, "Native Engine frame failed validation.")
        status: dict[str, Any] = {}
        try:
            status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        return {
            "frame": data,
            "stage": str(status.get("stage", session.stage)),
            "state": str(status.get("state", session.state)),
        }

    @routes.post("/operations/{operation_id}/monitor")
    async def reopen_monitor(operation_id: str) -> dict[str, bool]:
        item = find(operation_id)
        if item.id not in viewers:
            raise HTTPException(409, "This operation started without native monitoring.")
        return {"opened": await disk(monitor.reopen, item.id)}

    @routes.post("/research/replay")
    async def replay(
        target: Literal["spectra", "paper"],
        payload: bytes = Body(media_type="application/octet-stream"),
    ) -> dict[str, str]:
        try:
            request = await disk(workloads.decode, target, payload)
        except FinThesisError as exc:
            raise HTTPException(422, str(exc)) from exc

        async def run() -> object:
            return await workloads.run(context.paths, target, request)

        identity = await selected_registry_id(context.paths.root)
        if owner.active() or owner.shutdown.emergency:
            raise HTTPException(409, "Wait for owned work to finish before starting a replay.")
        owner.registry_identity = identity
        owner.launch(BY_KEY["research replay"], {"reference": target}, apply=run)
        assert owner.current
        return {"id": owner.current.id}

    @routes.post("/operations/{operation_id}/emergency-stop")
    async def interrupt(operation_id: str) -> dict[str, Any]:
        item = find(operation_id)
        if item is not owner.current or not owner.active() or owner.shutdown.emergency:
            raise HTTPException(409, "Choose the active Studio operation.")
        if not await owner.emergency_stop():
            raise HTTPException(
                409, "Cleanup is unconfirmed. Verify owned processes before restarting Studio."
            )
        owner.shutdown = Shutdown()
        return snapshot(item, context)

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
