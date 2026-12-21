"""Normalization profiles. Only validated drafts can be saved or installed."""

import hashlib
import platform
import tempfile
import tomllib
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.application import profiles as catalogue
from forge.historical.archives.storage.files import disk
from forge.historical.profiles import service as profiles
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio.operation_recipes import MAX_BYTES, SENSITIVE

type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type ProfileID = Annotated[str, Field(max_length=180, pattern="^" + profiles.PATTERN.pattern + "$")]


class ProfileDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    original: ProfileID | None = None
    version: Digest | None = None


class ProfileFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(max_length=MAX_BYTES, min_length=1)
    changes: dict[str, str] = Field(max_length=64)


class ProfileEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    draft: bool
    text: str = Field(max_length=MAX_BYTES, min_length=1)
    version: Digest


class ProfileInstall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    registry: str = Field(max_length=36, min_length=36)
    version: Digest


def checked(text: str) -> str:
    if (
        len(text.encode()) > MAX_BYTES
        or SENSITIVE.search(text)
        or safe_text(text, multiline=True) != text
    ):
        raise HTTPException(
            422, "Open oversized profiles and files containing private settings locally."
        )
    return text


def read(
    paths: ProjectPaths, name: str, draft: bool, version: str | None = None
) -> tuple[Path, bytes]:
    path = catalogue.draft_path(paths, name) if draft else profiles.installed(paths, name)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise HTTPException(404, "Select a regular managed profile or draft.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if version is not None and hashlib.sha256(raw).hexdigest() != version:
        raise HTTPException(409, "The profile changed since review. Refresh before continuing.")
    checked(raw.decode())
    return path, raw


def describe(paths: ProjectPaths, name: str, draft: bool) -> dict[str, object]:
    path, raw = read(paths, name, draft)
    version = hashlib.sha256(raw).hexdigest()
    if not draft and profiles.inspect(path)["sha256"] != version:
        raise HTTPException(409, "Installed profile changed. Refresh the catalogue.")
    return {"text": raw.decode(), "version": version, "draft": draft, "name": name}


def list_profiles(paths: ProjectPaths) -> dict[str, object]:
    directory = profiles.require_safe_path(
        paths, paths.engine_config_dir / "normalize/profile-drafts"
    )
    return {
        "installed": [entry["id"] for entry in profiles.discover(paths)],
        "drafts": sorted(
            file.stem
            for file in directory.glob("*.toml")
            if profiles.PATTERN.fullmatch(file.stem) and not file.is_symlink() and file.is_file()
        ),
        "supported": platform.system() in {"Linux", "Darwin"},
    }


def fields(name: str, text: str, changes: dict[str, str]) -> dict[str, object]:
    try:
        definition = tomllib.loads(checked(text))
        if definition.get("id") != name:
            raise HTTPException(
                422, "Keep the profile ID unchanged. Clone to create a different ID."
            )
        schema, values = catalogue.profile_form(definition, name)
        if changes:
            editable = {field.key: field for field in schema if field.key != "profile"}
            if not changes.keys() <= editable.keys():
                raise HTTPException(422, "Choose an editable profile field.")
            candidate, errors = catalogue.profile_form_candidate(
                text.encode(),
                schema,
                values,
                {key: editable[key].parse(value) for key, value in changes.items()},
            )
            if errors:
                raise HTTPException(
                    422, f"Check the TOML value for {next(iter(errors)).replace('--', '.')}."
                )
            return fields(name, candidate.decode(), {})
        return {
            "text": text,
            "fields": [
                {
                    "key": field.key,
                    "group": field.group,
                    "label": field.label,
                    "help": field.help,
                    "choices": field.choices,
                    "url": field.documentation_url,
                    "value": values[field.key],
                    "required": bool(field.required_when and field.required_when(values)),
                }
                for field in schema
                if field.key != "profile" and (not field.visible_when or field.visible_when(values))
            ],
        }
    except (ValueError, RecursionError) as error:
        raise HTTPException(422, "Check the profile TOML syntax and selected format.") from error


def supported() -> None:
    if platform.system() not in {"Linux", "Darwin"}:
        raise HTTPException(409, "Managed engine profiles require Linux or macOS.")


def validate(
    paths: ProjectPaths, name: str, request: ProfileEdit, *, save: bool = False
) -> dict[str, object]:
    supported()
    path, original = read(paths, name, request.draft, request.version)
    candidate = checked(request.text).encode()
    if not request.draft and (save or candidate != original):
        raise HTTPException(409, "Create a draft before changing an installed profile.")
    with tempfile.TemporaryDirectory(prefix="finthesis-profile-review-") as directory:
        frozen = Path(directory) / path.name
        frozen.write_bytes(candidate)
        try:
            result = profiles.validate(paths, frozen)
        except FinThesisError as error:
            message = (
                safe_text(str(error))
                .replace(directory, "<draft>")
                .replace(str(paths.root), "<workspace>")
            )
            raise HTTPException(422, message[:700]) from error
    if save:
        catalogue.update_draft(path, original, request.text)
    return {
        "name": name,
        "version": result["sha256"],
        "fingerprint": result["engine"]["fingerprint"],
        "validation": result["validation"],
        "saved": save,
    }


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/profiles")
    paths = context.paths

    @routes.get("")
    async def inventory() -> dict[str, object]:
        return await disk(list_profiles, paths)

    @routes.get("/{name}")
    async def inspect(name: ProfileID, draft: bool = False) -> dict[str, object]:
        return await disk(describe, paths, name, draft)

    @routes.post("/{name}/draft")
    async def create(name: ProfileID, body: ProfileDraft) -> dict[str, object]:
        def apply() -> dict[str, object]:
            supported()
            with WorkspaceOwnership(paths):
                if catalogue.draft_path(paths, name).exists():
                    raise HTTPException(409, "Open the existing draft to continue editing.")
                if body.original and body.version:
                    source, _ = read(paths, body.original, False, body.version)
                    if body.original == name:
                        profiles.create_draft(paths, name)
                    else:
                        catalogue.clone_profile(paths, source, name)
                elif body.original or body.version:
                    raise HTTPException(
                        422, "Select the original profile and its reviewed version."
                    )
                else:
                    profiles.new_draft(paths, name)
                return describe(paths, name, True)

        return await disk(apply)

    @routes.post("/{name}/form")
    async def form(name: ProfileID, body: ProfileFields) -> dict[str, object]:
        return await disk(fields, name, body.text, body.changes)

    @routes.post("/{name}/validate")
    async def check(name: ProfileID, body: ProfileEdit) -> dict[str, object]:
        return await disk(validate, paths, name, body)

    @routes.post("/{name}/save")
    async def save(name: ProfileID, body: ProfileEdit) -> dict[str, object]:
        def apply() -> dict[str, object]:
            with WorkspaceOwnership(paths):
                return validate(paths, name, body, save=True)

        return await disk(apply)

    @routes.post("/{name}/install")
    async def install(name: ProfileID, body: ProfileInstall) -> dict[str, str]:
        supported()
        with WorkspaceOwnership(paths):
            if await selected_registry_id(paths.root) != body.registry:
                raise HTTPException(409, "Review the selected registry again.")
            source, _ = await disk(read, paths, name, True, body.version)
            result = await profiles.register(paths, name, source, expected_sha256=body.version)
        return {
            "name": name,
            "publication": str(result["publication"]),
            "version": str(result["sha256"]),
        }

    return routes
