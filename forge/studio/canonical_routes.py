"""Canonical event schemas and custom canonical normalization in Studio."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.application.actions import BY_KEY
from forge.application.controller import Controller, Operation
from forge.canonical import merge as merge_service
from forge.canonical import publications as publication_service
from forge.canonical import service, workflow
from forge.historical.archives.storage.files import disk
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext

MAX_TEXT = 262_144


class SchemaText(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class SchemaRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    registry: str = Field(max_length=36, min_length=36)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class RecordingRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=4096)
    instrument_id: int = Field(gt=0)
    format: Literal["csv", "jsonl"]
    container: Literal["plain", "gzip", "zip", "tar_gzip"] = "plain"
    member: str | None = Field(default=None, max_length=1024)
    header: bool | None = None
    delimiter: str | None = Field(default=None, min_length=1, max_length=1)


class RecordingInspection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=4096)
    format: Literal["csv", "jsonl"]
    container: Literal["plain", "gzip", "zip", "tar_gzip"] = "plain"
    member: str | None = Field(default=None, max_length=1024)
    header: bool | None = None
    delimiter: str | None = Field(default=None, min_length=1, max_length=1)


class NormalizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    registry: str | None = Field(default=None, max_length=36, min_length=36)
    profile_id: str = Field(min_length=1, max_length=180)
    recording_id: int = Field(gt=0)
    dataset_name: str | None = Field(default=None, max_length=64)
    execute: bool = False
    background: bool = False


class MergeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    registry: str | None = Field(default=None, max_length=36, min_length=36)
    dataset_ids: list[int] = Field(min_length=2, max_length=256)
    dataset_name: str | None = Field(default=None, max_length=64)
    execute: bool = False
    background: bool = False


def _normalization_summary(prepared: dict[str, object]) -> dict[str, object]:
    job = prepared["job"]
    output = prepared["output"]
    plan = prepared["plan"]
    assert isinstance(job, dict) and isinstance(output, dict) and isinstance(plan, dict)
    return {
        "job_id": job["job_id"],
        "dataset_id": job["dataset_id"],
        "dataset_root": output["dataset_path"],
        "header_check": prepared.get("header_check", {}),
        "columns": plan["columns"],
        "schema": prepared["schema"],
        "profile": prepared["profile"],
    }


def _merge_summary(prepared: dict[str, object]) -> dict[str, object]:
    document = prepared["merge"]
    output = prepared["output"]
    assert isinstance(document, dict) and isinstance(output, dict)
    return {
        "job_id": document["job_id"],
        "dataset_id": document["dataset_id"],
        "dataset_root": output["dataset_path"],
        "schema": prepared["schema"],
        "inputs": prepared["inputs"],
    }


def _inventory(paths: ProjectPaths) -> dict[str, object]:
    return {
        "builtin": [item.as_dict() for item in service.builtin_schemas()],
        "custom": [item.as_dict() for item in service.installed_schemas(paths)],
    }


def _show(paths: ProjectPaths, reference: str) -> dict[str, object]:
    schema_id, version = service.split_reference(reference)
    builtin = service.builtin_schema(schema_id)
    if builtin is not None and version in (None, 1):
        return {"schema": builtin.as_dict(), "read_only": True}
    installed = service.find_installed(paths, schema_id, version)
    return {"schema": installed.as_dict(include_definition=True), "read_only": False}


def _validate(paths: ProjectPaths, text: str) -> dict[str, object]:
    validation = service.validate_schema_text(paths, text)
    return {
        "valid": validation.valid,
        "schema": validation.schema_summary.model_dump()
        if validation.schema_summary is not None
        else None,
        "issues": [issue.model_dump() for issue in validation.issues],
    }


def router(context: ApplicationContext, controller: Controller | None = None) -> APIRouter:
    routes = APIRouter()
    paths = context.paths
    owner = controller or Controller(context)

    def operation(operation_id: str) -> Operation:
        items = ([owner.current] if owner.current is not None else []) + owner.history
        for item in items:
            if item.id == operation_id and item.title.startswith("canonical "):
                return item
        raise HTTPException(404, "Canonical operation expired. Inspect Runs for retained evidence.")

    def report(value: str) -> None:
        current = owner.current
        if current is None:
            return
        current.progress = value
        current.record(value)

    async def launch(
        action_key: str,
        reference: str,
        apply: Callable[[], Awaitable[object]],
        background: bool,
    ) -> tuple[Operation, dict[str, object] | None]:
        if owner.shutdown.emergency:
            raise HTTPException(409, "Emergency shutdown has started.")
        registry = await selected_registry_id(paths.root)
        if owner.active() or owner.shutdown.emergency:
            raise HTTPException(409, "Another operation is active. Wait for cleanup in Runs.")
        owner.registry_identity = registry
        try:
            task = owner.launch(
                BY_KEY[action_key],
                {"reference": reference},
                apply=apply,
            )
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        launched = owner.current
        assert launched is not None
        if background:
            return launched, None
        await task
        if launched.state == "failed":
            raise HTTPException(422, launched.error or "Canonical operation failed.")
        if launched.state in {"blocked", "interrupted", "cancelled"}:
            raise HTTPException(409, launched.error or f"Canonical operation {launched.state}.")
        result = launched.result
        assert isinstance(result, dict)
        return launched, result

    @routes.get("/schemas")
    async def inventory() -> dict[str, object]:
        try:
            return await disk(_inventory, paths)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/schemas/validate")
    async def validate(body: SchemaText) -> dict[str, object]:
        try:
            validation = await service.validate_schema_text_async(paths, body.text)
            return {
                "valid": validation.valid,
                "schema": validation.schema_summary.model_dump()
                if validation.schema_summary is not None
                else None,
                "issues": [issue.model_dump() for issue in validation.issues],
            }
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/schemas/register")
    async def register(body: SchemaRegistration) -> dict[str, object]:
        if await selected_registry_id(paths.root) != body.registry:
            raise HTTPException(409, "Review the selected registry again.")
        try:
            with WorkspaceOwnership(paths):
                return await service.register_schema(paths, body.text)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.get("/schemas/{reference}")
    async def show(reference: str) -> dict[str, object]:
        try:
            return await disk(_show, paths, reference)
        except FinThesisError as error:
            raise HTTPException(404, str(error)) from error

    @routes.get("/canonical/profiles")
    async def profiles() -> dict[str, object]:
        try:
            return {"profiles": await disk(service.installed_profiles, paths)}
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/canonical/profiles/validate")
    async def validate_profile(body: SchemaText) -> dict[str, object]:
        try:
            return await service.validate_custom_profile_async(paths, body.text)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/canonical/profiles/register")
    async def register_profile(body: SchemaText) -> dict[str, object]:
        try:
            with WorkspaceOwnership(paths):
                return await service.register_custom_profile_async(paths, body.text)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.get("/canonical/recordings")
    async def recordings() -> dict[str, object]:
        return {"recordings": await workflow.recordings(paths)}

    def resolve_candidate(raw: str) -> Path:
        candidate = Path(raw).expanduser()
        return (
            candidate.resolve() if candidate.is_absolute() else (paths.root / candidate).resolve()
        )

    @routes.post("/canonical/recordings/inspect")
    async def inspect_recording(body: RecordingInspection) -> dict[str, object]:
        candidate = await disk(resolve_candidate, body.path)
        try:
            return await workflow.inspect_recording_with_engine_async(
                paths,
                candidate,
                format=body.format,
                container=body.container,
                member=body.member,
                header=body.header,
                delimiter=body.delimiter,
            )
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/canonical/recordings")
    async def register_recording(body: RecordingRegistration) -> dict[str, object]:
        try:
            recording = await workflow.register_recording(
                paths,
                path=Path(body.path),
                instrument_id=body.instrument_id,
                format=body.format,
                container=body.container,
                member=body.member,
                header=body.header,
                delimiter=body.delimiter,
            )
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error
        return {"recording": recording.as_dict()}

    @routes.get("/canonical/datasets")
    async def datasets(
        schema_id: str | None = None,
        schema_version: int | None = None,
        schema_fingerprint: str | None = None,
        instrument_id: int | None = None,
        exchange: str | None = None,
        operation: str | None = None,
    ) -> dict[str, object]:
        return {
            "publications": await publication_service.find_publications(
                paths,
                schema_id=schema_id,
                schema_version=schema_version,
                schema_fingerprint=schema_fingerprint,
                instrument_id=instrument_id,
                exchange=exchange,
                operation=operation,
            )
        }

    @routes.get("/canonical/datasets/{dataset_id}")
    async def dataset_detail(dataset_id: int) -> dict[str, object]:
        try:
            publications = await publication_service.find_publications(paths)
            publication = next(
                (item for item in publications if item["dataset_id"] == dataset_id), None
            )
            if publication is None:
                raise HTTPException(404, "Custom canonical dataset is not registered.")
            integrity = await publication_service.publication_integrity(paths, dataset_id)
            lineage = await publication_service.publication_lineage(paths, dataset_id)
        except FinThesisError as error:
            raise HTTPException(404, str(error)) from error
        return {"publication": publication, "integrity": integrity, "lineage": lineage}

    async def check_registry(registry: str | None) -> None:
        if registry is not None and await selected_registry_id(paths.root) != registry:
            raise HTTPException(409, "Review the selected registry again.")

    @routes.get("/canonical/operations/{operation_id}")
    async def operation_result(operation_id: str) -> dict[str, object]:
        item = operation(operation_id)
        return {
            "id": item.id,
            "state": item.state,
            "action": item.title,
            "reference": item.reference,
            "error": item.error,
            "result": item.result,
        }

    @routes.post("/canonical/normalize")
    async def normalize(body: NormalizationRequest) -> dict[str, object]:
        await check_registry(body.registry)
        try:
            if not body.execute:

                async def prepare() -> object:
                    report("preparing canonical normalization")
                    prepared = await workflow.prepare_job(
                        paths,
                        profile_id=body.profile_id,
                        recording_id=body.recording_id,
                        dataset_name=body.dataset_name,
                    )
                    return {
                        "prepared": _normalization_summary(prepared),
                        "status": "completed",
                    }

                _, result = await launch(
                    "canonical normalize prepare",
                    body.dataset_name or body.profile_id,
                    prepare,
                    False,
                )
                assert result is not None
                return {"prepared": result["prepared"]}

            async def execute() -> object:
                report("preparing canonical normalization")
                prepared = await workflow.prepare_job(
                    paths,
                    profile_id=body.profile_id,
                    recording_id=body.recording_id,
                    dataset_name=body.dataset_name,
                )
                summary = _normalization_summary(prepared)
                receipt = await workflow.execute_job(paths, prepared, progress=report)
                return {"prepared": summary, "receipt": receipt, "status": "completed"}

            launched, result = await launch(
                "canonical normalize",
                body.dataset_name or body.profile_id,
                execute,
                body.background,
            )
            if body.background:
                return {
                    "operation": {
                        "id": launched.id,
                        "state": launched.state,
                        "action": launched.title,
                        "reference": launched.reference,
                    }
                }
            assert result is not None
            return {"prepared": result["prepared"], "receipt": result["receipt"]}
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/canonical/merge")
    async def merge(body: MergeRequest) -> dict[str, object]:
        await check_registry(body.registry)
        try:
            if not body.execute:

                async def prepare_merge() -> object:
                    report("preparing canonical merge")
                    prepared = await merge_service.prepare_merge_job(
                        paths,
                        dataset_ids=list(body.dataset_ids),
                        dataset_name=body.dataset_name,
                    )
                    return {"prepared": _merge_summary(prepared), "status": "completed"}

                _, result = await launch(
                    "canonical merge prepare",
                    body.dataset_name or ",".join(map(str, body.dataset_ids)),
                    prepare_merge,
                    False,
                )
                assert result is not None
                return {"prepared": result["prepared"]}

            async def execute_merge() -> object:
                report("preparing canonical merge")
                prepared = await merge_service.prepare_merge_job(
                    paths,
                    dataset_ids=list(body.dataset_ids),
                    dataset_name=body.dataset_name,
                )
                summary = _merge_summary(prepared)
                receipt = await merge_service.execute_merge(paths, prepared, progress=report)
                return {"prepared": summary, "receipt": receipt, "status": "completed"}

            launched, result = await launch(
                "canonical merge",
                body.dataset_name or ",".join(map(str, body.dataset_ids)),
                execute_merge,
                body.background,
            )
            if body.background:
                return {
                    "operation": {
                        "id": launched.id,
                        "state": launched.state,
                        "action": launched.title,
                        "reference": launched.reference,
                    }
                }
            assert result is not None
            return {"prepared": result["prepared"], "receipt": result["receipt"]}
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    return routes
