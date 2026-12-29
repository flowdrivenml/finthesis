"""A reviewed draft of the application settings file."""

from dataclasses import dataclass
from os import environ
from os import path as os_path
from pathlib import Path
from typing import Any, cast

from forge.application.settings import application_fields, change_toml
from forge.historical.engine.runtime_config import (
    Snapshot,
    configured_at,
    create_entry,
    identity,
    native,
    parse_document,
    read_snapshot,
    replace_entry,
    typed_value,
)
from forge.shared.config.loader import configuration_errors
from forge.shared.config.models import AppSettings
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext

EDITOR_KINDS = frozenset(
    {"enum", "boolean", "integer", "rate", "bytes", "mib", "milliseconds", "string", "path"}
)
def editable(field: dict[str, Any]) -> bool:
    return bool(field["mutable"]) and field["kind"] in EDITOR_KINDS


def validate_application(data: bytes, path: Path) -> AppSettings:
    import tomllib

    with configuration_errors(path):
        return AppSettings.model_validate(tomllib.loads(data.decode("utf-8")))


@dataclass(frozen=True)
class ApplicationChange:
    candidate: bytes
    fields: list[dict[str, Any]]
    settings: AppSettings


class ConfigurationDraft:
    def __init__(self, context: ApplicationContext) -> None:
        self.context = context
        self.path = context.settings_file or context.paths.settings_file
        self.original: Snapshot | None = (
            read_snapshot(self.path) if self.path.exists() or self.path.is_symlink() else None
        )
        self.initial = self.original.data if self.original else b""
        self.candidate = self.initial
        self.checked: bytes | None = None
        self.fields: list[dict[str, Any]] = []
        self.status = ""
        self.inspect()
        self.baseline = {field["path"]: field for field in self.fields}

    def inspect(self) -> None:
        self.checked = None
        configured = {}
        try:
            configured = parse_document(self.candidate)
            settings = validate_application(self.candidate, self.path)
        except FinThesisError as error:
            self.status = str(error)
            settings = self.context.settings
        else:
            self.checked = self.candidate
        self.schema_version = settings.version
        self.fields = []
        for entry in application_fields(settings):
            path = str(entry["path"])
            spec = cast(dict[str, Any], entry["constraints"])
            schema = (
                next(
                    (
                        item
                        for item in cast(list[dict[str, Any]], spec["anyOf"])
                        if item.get("type") != "null"
                    ),
                    dict[str, Any](),
                )
                if "anyOf" in spec
                else spec
            )
            value, source = configured_at(configured, path)
            effective_source = "Application TOML" if source else "Built-in default"
            if path == "presentation.editor" and not entry["current"]:
                effective_source = next(
                    (
                        f"{name} (resolved at editor launch)"
                        for name in ("VISUAL", "EDITOR")
                        if environ.get(name)
                    ),
                    "nvim (default)",
                )
            if path == "presentation.color" and entry["current"] == "auto":
                effective_source += " · terminal detection and NO_COLOR"
            resolved_path = None
            if path == "storage.data_root":
                selected = Path(settings.storage.data_root).expanduser()
                resolved_path = str((self.context.paths.root / selected).resolve())
            self.fields.append(
                {
                    **entry,
                    "configured": native(value),
                    "configured_path": source,
                    "effective": entry["current"],
                    "effective_source": effective_source,
                    "resolved_path": resolved_path,
                    "effective_known": self.checked is not None,
                    "purpose": spec.get("description", ""),
                    "choices": schema.get("enum", []),
                    "required": False,
                    "mutable": path != "version",
                    "kind": "enum"
                    if "enum" in schema
                    else {
                        "integer": "integer",
                        "number": "rate",
                        "boolean": "boolean",
                        "string": "path" if path == "storage.data_root" else "string",
                    }.get(str(schema.get("type")), "unknown"),
                    "constraint": {
                        k: v for k, v in schema.items() if k not in {"type", "enum"}
                    },
                }
            )
        if self.checked is None:
            return
        self.status = "Validated"

    def patch(self, field: dict[str, Any], raw: str | None) -> None:
        path = field["path"]
        if not editable(field):
            raise FinThesisError(f"{path} is read-only.")
        value: object = None
        if raw is not None:
            kind = field["kind"]
            if kind in {"enum", "rate", "boolean"}:
                value = typed_value(field, raw)
            elif kind == "integer":
                value = int(raw)
            else:
                value = raw
        self.candidate = change_toml(self.candidate, path, value)

    def check_editor_source(self) -> None:
        """Check the captured settings snapshot before importing a reviewed editor draft."""
        original = self.original
        if original is None:
            unchanged = not os_path.lexists(self.path)
        else:
            current = read_snapshot(self.path)
            unchanged = (
                identity(current.info) == identity(original.info)
                and current.data == original.data
                and os_path.samestat(current.directory, original.directory)
            )
        if not unchanged:
            raise FinThesisError(
                "The configuration changed during editing. The editor draft was kept."
            )

    def preview(self) -> ApplicationChange:
        settings = validate_application(self.candidate, self.path)
        before = validate_application(self.initial, self.path)
        if settings.storage.data_root != before.storage.data_root:
            ProjectPaths.resolve(
                root=self.context.paths.root, data_root=Path(settings.storage.data_root)
            )
        old = parse_document(self.initial)
        new = parse_document(self.candidate)
        for version in (old.get("version", 1), new.get("version", 1)):
            if version != before.version:
                raise FinThesisError("Application schema identity is immutable.")
        return ApplicationChange(
            self.candidate,
            [
                {
                    "path": entry["path"],
                    "before": prior["current"],
                    "after": entry["current"],
                    "explicit before": configured_at(old, str(entry["path"]))[1] is not None,
                    "explicit after": configured_at(new, str(entry["path"]))[1] is not None,
                }
                for prior, entry in zip(
                    application_fields(before), application_fields(settings), strict=True
                )
                if prior["current"] != entry["current"]
                or configured_at(old, str(entry["path"])) != configured_at(new, str(entry["path"]))
            ],
            settings,
        )

    def apply(self, change: ApplicationChange) -> None:
        if change.candidate != self.candidate:
            raise FinThesisError("Draft changed after validation. Review it again.")
        from forge.historical.authoring import recipe_writer

        if self.original:
            with recipe_writer(self.path):
                replace_entry(self.path, self.original, change.candidate)
        else:
            create_entry(self.path, change.candidate)
