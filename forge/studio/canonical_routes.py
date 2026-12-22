"""Canonical event schemas and custom canonical normalization in Studio."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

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


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter()
    paths = context.paths

    @routes.get("/schemas")
    async def inventory() -> dict[str, object]:
        try:
            return await disk(_inventory, paths)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/schemas/validate")
    async def validate(body: SchemaText) -> dict[str, object]:
        try:
            return await disk(_validate, paths, body.text)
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
            return await disk(service.validate_custom_profile, paths, body.text)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.post("/canonical/profiles/register")
    async def register_profile(body: SchemaText) -> dict[str, object]:
        try:
            with WorkspaceOwnership(paths):
                return await disk(service.register_custom_profile, paths, body.text)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from error

    @routes.get("/canonical/recordings")
    async def recordings() -> dict[str, object]:
        return {"recordings": await workflow.recordings(paths)}

    @routes.get("/canonical/datasets")
    async def datasets() -> dict[str, object]:
        return {"publications": await workflow.find_publications(paths)}

    return routes
