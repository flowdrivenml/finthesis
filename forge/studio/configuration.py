"""Multi-field reviews using Forge's checked TOML drafts and guarded writers."""

import hashlib
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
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
from forge.studio.operation_recipes import SENSITIVE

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
    constraint: dict[str, Any] = Field(default_factory=dict)
    default: str | None = None


class SettingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field: str = Field(max_length=180)
    value: str | None = Field(max_length=80)


class SettingEdit(SettingUpdate):
    section: Section
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    additional: list[SettingUpdate] = Field(default_factory=list[SettingUpdate], max_length=63)


class Difference(BaseModel):
    field: str
    before: str
    after: str
    source: str


class SettingReview(Difference):
    id: str
    updates: list[Difference]
    acknowledgement: bool


class SettingConfirmation(BaseModel):
    acknowledge: bool = False
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


@dataclass(frozen=True)
class Pending:
    expires: float
    draft: ConfigurationDraft
    change: ApplicationChange | Change | PipelineChange
    root: tuple[str, str] | None


def data_roots(context: ApplicationContext) -> dict[str, str]:
    """Only the launching process grants access to additional existing directories."""
    result: dict[str, str] = {}
    for entry in os.environ.get("FINTHESIS_DATA_ROOTS", "").split(os.pathsep):
        path = Path(entry)
        if (
            not path.is_absolute()
            or path.parent == path
            or not entry.isprintable()
            or SENSITIVE.search(entry)
        ):
            continue
        try:
            if (
                path.resolve() != path
                or not path.is_dir()
                or path == Path.home()
                or context.paths.root.is_relative_to(path)
            ):
                continue
            if any((path / name).is_symlink() for name in ("raw", "datasets", "runs", ".jobs")):
                continue
            info = path.stat()
        except (OSError, RuntimeError):
            continue
        identity = hashlib.sha256(repr((entry, info.st_dev, info.st_ino)).encode()).hexdigest()[:12]
        result[f"{path.name[:50]} · {identity}"] = entry
    return result


def allowed(draft: ConfigurationDraft, field: dict[str, Any]) -> bool:
    if draft.component == "application" and field["path"] == "storage.data_root":
        return (
            draft.path == draft.context.paths.settings_file
            and editable(field)
            and bool(data_roots(draft.context))
        )
    if not editable(field) or field["kind"] not in {
        "enum",
        "boolean",
        "integer",
        "bytes",
        "mib",
        "rate",
        "milliseconds",
    }:
        return False
    if draft.component == "application":
        return draft.path == draft.context.paths.settings_file and field["path"] in APP_FIELDS
    return field["risk"] in {"ordinary", "resource-sensitive", "integrity-critical"}


def display(field: dict[str, Any]) -> str:
    value = field["effective"]
    if field["path"] == "presentation.editor":
        return "Configured" if value else "Automatic"
    if field["path"] == "storage.data_root":
        return "Workspace data" if value == "data" else "Custom location"
    if field["kind"] in {"string", "path"}:
        return "Configured location" if value else "Unset"
    if isinstance(value, bool):
        return str(value).lower()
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
    locations = (
        data_roots(draft.context) if field["path"] == "storage.data_root" and can_edit else {}
    )
    selected = next((key for key, entry in locations.items() if entry == field["effective"]), None)
    return Setting(
        field=field["path"],
        value=selected or display(field),
        source=source,
        purpose=field["purpose"],
        kind=field["kind"],
        version=version,
        risk=field.get("risk", "ordinary"),
        choices=list(locations)
        if locations
        else ["true", "false"]
        if field["kind"] == "boolean"
        else [str(item) for item in field.get("choices", [])],
        editable=can_edit,
        reset=can_edit and explicit and (section == "pipeline" or not field["required"]),
        constraint={
            key: value
            for key, value in field.get("constraint", {}).items()
            if key
            in {
                "minimum",
                "maximum",
                "exclusiveMinimum",
                "exclusiveMaximum",
                "minLength",
                "maxLength",
                "pattern",
            }
        }
        if isinstance(field.get("constraint"), dict)
        else {},
        default=str(field["default"]) if field.get("default") is not None else None,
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
            originals: dict[str, Setting] = {}
            root: tuple[str, str] | None = None
            for update in [edit, *edit.additional]:
                field = draft.baseline.get(update.field)
                if not field or not allowed(draft, field):
                    raise HTTPException(403, "This field is read-only in Studio.")
                if update.field in originals:
                    raise HTTPException(422, "Each field can appear only once.")
                before = describe(draft, field, version)
                if update.value is None and not before.reset:
                    raise HTTPException(422, "This field cannot be reset.")
                originals[update.field] = before
                value = update.value
                if update.field == "storage.data_root" and value is not None:
                    location = data_roots(context).get(value)
                    if location is None:
                        raise HTTPException(403, "Choose a data root authorized at Studio startup.")
                    root = (value, location)
                    value = location
                draft.patch(field, value)
            change = draft.preview()
            changed = change.changes if isinstance(change, PipelineChange) else change.fields
            if {item["path"] for item in changed} != set(originals):
                raise HTTPException(422, "Review only fields with a change. Check linked settings.")
            draft.inspect()
            if draft.checked is None:
                raise HTTPException(422, "The proposed change failed validation.")
            values = {item["path"]: describe(draft, item, version) for item in draft.fields}
            updates = [
                Difference(
                    field=name,
                    before=before.value,
                    after=values[name].value,
                    source=values[name].source,
                )
                for name, before in originals.items()
            ]
            review = SettingReview(
                id=uuid4().hex,
                **updates[0].model_dump(),
                updates=updates,
                acknowledgement=any(
                    item.risk == "integrity-critical" for item in originals.values()
                ),
            )
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                422, "Check the field type, range and related settings. No changes were saved."
            ) from error
        with lock:
            if len(pending) >= 8:
                pending.popitem(last=False)
            pending[review.id] = Pending(time.monotonic() + 300, draft, change, root)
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
                    if entry.root and data_roots(context).get(entry.root[0]) != entry.root[1]:
                        raise HTTPException(409, "The authorized data root changed. Review again.")
                    draft.check_editor_source()
                    draft.apply(entry.change, acknowledged=False)
                return {"message": "Application settings saved. Restart Studio to use them."}
            # Runtime services take their own workspace and managed binary locks.
            draft.apply(entry.change, acknowledged=request.acknowledge)
            return {"message": "Runtime settings saved for subsequent operations."}
        except (FinThesisError, OSError, ValueError) as error:
            raise HTTPException(
                409, "Workspace busy or settings changed. Refresh and review again."
            ) from error

    return api
