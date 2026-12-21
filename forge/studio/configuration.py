"""One-field reviews using Forge's checked TOML drafts and guarded writers."""

import hashlib
import time
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.application.configuration import ApplicationChange, ConfigurationDraft, editable
from forge.historical.engine.pipeline_runtime import PipelineChange
from forge.historical.engine.runtime_config import Change
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext

type Section = Literal["application", "normalize", "merge", "convert", "pipeline"]

APP_FIELDS = {
    "presentation.mode",
    "presentation.color",
    "http.timeout_seconds",
    "http.requests_per_second",
    "http.max_concurrent",
    "http.max_attempts",
}


class Setting(BaseModel):
    field: str
    value: str
    source: str
    version: str
    purpose: str
    kind: str
    choices: list[str]
    editable: bool
    reset: bool
    risk: str


class SettingEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    section: Section
    field: str = Field(max_length=180)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    value: str | None = Field(max_length=80)


class SettingReview(BaseModel):
    id: str
    field: str
    before: str
    after: str
    source: str


class SettingConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


@dataclass(frozen=True)
class Pending:
    expires: float
    draft: ConfigurationDraft
    change: ApplicationChange | Change | PipelineChange


def allowed(draft: ConfigurationDraft, field: dict[str, Any]) -> bool:
    if not editable(field) or field["kind"] not in {
        "enum",
        "integer",
        "bytes",
        "mib",
        "rate",
        "milliseconds",
    }:
        return False
    if draft.component == "application":
        return draft.path == draft.context.paths.settings_file and field["path"] in APP_FIELDS
    return field["risk"] in {"ordinary", "resource-sensitive"}


def display(field: dict[str, Any]) -> str:
    value = field["effective"]
    if field["path"] == "presentation.editor":
        return "Configured" if value else "Automatic"
    if field["path"] == "storage.data_root":
        return "Workspace data" if value == "data" else "Custom location"
    if field["kind"] in {"string", "path"}:
        return "Configured location" if value else "Unset"
    return str(value) if value is not None else "Unset"


def describe(draft: ConfigurationDraft, field: dict[str, Any], version: str) -> Setting:
    explicit = field["configured_path"] is not None
    section = draft.component
    if section == "application":
        source = "Application TOML" if explicit else "Default"
    else:
        source = (
            f"{section}.toml"
            if explicit
            else ("Inherited" if section == "pipeline" else "Engine default")
        )
    can_edit = allowed(draft, field)
    return Setting(
        field=field["path"],
        value=display(field),
        source=source,
        purpose=field["purpose"],
        kind=field["kind"],
        version=version,
        risk=field.get("risk", "ordinary"),
        choices=[str(item) for item in field.get("choices", [])],
        editable=can_edit,
        reset=can_edit and explicit and (section == "pipeline" or not field["required"]),
    )


def current(context: ApplicationContext, section: Section) -> tuple[ConfigurationDraft, str]:
    if section not in ("application", "pipeline"):
        context.paths.runtime_config(section)
    draft = ConfigurationDraft(context, section)
    if draft.checked is None or len(draft.initial) > 1_048_576:
        raise HTTPException(409, "Cannot validate this file. Check the TOML and installed Engine.")
    # Include inherited effective settings in the displayed version.
    version = hashlib.sha256(draft.initial)
    for field in draft.fields:
        version.update(repr((field["path"], display(field))).encode())
    return draft, version.hexdigest()


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/configuration")
    pending: OrderedDict[str, Pending] = OrderedDict()
    lock = Lock()

    @api.get("")
    def settings(section: Section = "application") -> list[Setting]:
        try:
            draft, version = current(context, section)
            return [describe(draft, field, version) for field in draft.fields]
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409,
                "Cannot read these settings. Check the configuration file and installed Engine.",
            ) from error

    @api.post("/preview")
    def preview(edit: SettingEdit) -> SettingReview:
        try:
            draft, version = current(context, edit.section)
            if version != edit.version:
                raise HTTPException(
                    409, "Settings have changed. Refresh and review the current value."
                )
            field = draft.baseline.get(edit.field)
            if not field or not allowed(draft, field):
                raise HTTPException(403, "This field is read-only in Studio.")
            before = describe(draft, field, version)
            if edit.value is None and not before.reset:
                raise HTTPException(422, "This field cannot be reset.")
            draft.patch(field, edit.value)
            change = draft.preview()
            changed = change.changes if isinstance(change, PipelineChange) else change.fields
            if len(changed) != 1 or changed[0]["path"] != edit.field:
                raise HTTPException(
                    422,
                    "Choose a different value. Changes affecting multiple settings require ft tui.",
                )
            draft.inspect()
            if draft.checked is None:
                raise HTTPException(422, "The proposed change failed validation.")
            after = describe(
                draft, next(item for item in draft.fields if item["path"] == edit.field), version
            )
            review = SettingReview(
                id=uuid4().hex,
                field=edit.field,
                before=before.value,
                after=after.value,
                source=after.source,
            )
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                422, "Check the field type, range and related settings. No changes were saved."
            ) from error
        with lock:
            if len(pending) >= 8:
                pending.popitem(last=False)
            pending[review.id] = Pending(time.monotonic() + 300, draft, change)
        return review

    @api.post("/confirm")
    def apply(request: SettingConfirmation) -> dict[str, str]:
        with lock:
            entry = pending.pop(request.id, None)
        if not entry or entry.expires < time.monotonic():
            raise HTTPException(409, "Review expired or already used. Refresh before retrying.")
        try:
            draft = entry.draft
            if isinstance(entry.change, ApplicationChange):
                with WorkspaceOwnership(context.paths):
                    draft.check_editor_source()
                    draft.apply(entry.change, acknowledged=False)
                return {"message": "Application settings saved. Restart Studio to use them."}
            # Runtime services take their own workspace and managed binary locks.
            draft.apply(entry.change, acknowledged=False)
            return {"message": "Runtime settings saved for subsequent operations."}
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409, "Workspace busy or settings changed. Refresh and review again."
            ) from error

    return api
