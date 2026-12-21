"""Resolve only named managed recipes, preserving original TOML bytes through review."""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

import tomlkit
from fastapi import HTTPException
from pydantic import ValidationError
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT, DateTime, InlineTable, Table

from forge.application.actions import WORKFLOW_CONTROLS
from forge.historical.archives.config import AcquisitionConfig
from forge.historical.archives.templates import ACQUISITION_TEMPLATE
from forge.historical.authoring import publish_new, recipe_writer, replace_reviewed
from forge.historical.conversion import recipes as conversion
from forge.historical.imports.models import ImportConfig
from forge.historical.merge import service as merge
from forge.historical.merge.config import DerivedRecipe
from forge.historical.normalization.config import ExactRecipe, NormalizationRecipe
from forge.historical.pipelines.config import PipelineRecipe
from forge.historical.registration.models import Recipe as Registration
from forge.shared.config.library import config_filename, list_config_names, resolve_config_file
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text

type Family = Literal[
    "pipeline", "acquisition", "normalize", "merge", "convert", "import", "registration"
]
FAMILIES: dict[Family, tuple[str, str]] = {
    "pipeline": ("pipeline", "pipeline"),
    "acquisition": ("acquisition", "acquisition"),
    "normalize": ("normalization", "normalize"),
    "merge": ("merge", "merge"),
    "convert": ("conversion", "convert"),
    "import": ("import", "acquisition import"),
    "registration": ("import/registration", "acquisition register"),
}
TEMPLATES: dict[Family, str] = {
    "pipeline": ACQUISITION_TEMPLATE.replace("version = 1", "version = 2", 1),
    "acquisition": ACQUISITION_TEMPLATE,
    "normalize": ACQUISITION_TEMPLATE,
    "merge": merge.TEMPLATE,
}
MAX_BYTES = 131072
SENSITIVE = re.compile(
    r"(?i)password|credential|authorization|secret|token|\bdsn\b|database_url|api[-_ ]?key|cookie|://[^\s]+@"
)


def library(paths: ProjectPaths, family: Family) -> Path:
    directory = paths.workflow_dir(FAMILIES[family][0])
    if directory.resolve() != directory:
        raise HTTPException(409, "Studio needs a managed recipe library without symbolic links.")
    return directory


def inventory(paths: ProjectPaths) -> list[dict[str, object]]:
    return [
        {
            "family": family,
            "actions": WORKFLOW_CONTROLS[key],
            "recipes": list_config_names(library(paths, family)),
            "template": TEMPLATES.get(family),
        }
        for family, (_, key) in FAMILIES.items()
    ]


@dataclass(frozen=True)
class Source:
    path: Path
    submitted: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.submitted).hexdigest()


def read_source(paths: ProjectPaths, family: Family, name: str, *, create: bool = False) -> Source:
    directory = library(paths, family)
    try:
        path = directory / config_filename(name)
        if path.is_symlink() or path != resolve_config_file(directory, name):
            raise HTTPException(409, "Select an original managed recipe.")
        if create:
            if path.exists():
                raise HTTPException(409, "Recipe already exists. Choose a different name.")
            return Source(path, b"")
        if not path.is_file() or path.stat().st_nlink != 1:
            raise HTTPException(404, "Select a regular managed recipe.")
        with path.open("rb") as stream:
            submitted = stream.read(MAX_BYTES + 1)
        if len(submitted) > MAX_BYTES:
            raise HTTPException(413, "Use the local editor for recipes over 128 KiB.")
        text = submitted.decode("utf-8")
        if SENSITIVE.search(text) or text != safe_text(text, multiline=True):
            raise HTTPException(409, "This file may contain private settings. Review it locally.")
        return Source(path, submitted)
    except (OSError, ValueError, FinThesisError) as error:
        raise HTTPException(422, "Select a valid recipe in the managed library.") from error


def _check_timestamp(raw: str) -> None:
    if re.search(r"\d{2}:\d{2}:\d{2}[.,]\d{6}\d*[1-9]", raw):
        raise HTTPException(422, "Use at most microsecond precision for datetime boundaries.")


def _check_bounds(node: Any) -> None:
    # tomllib and datetime.fromisoformat silently discard sub-microsecond digits.
    # Inspect the original tokens, including quoted strings, before conversion.
    if isinstance(node, (tomlkit.TOMLDocument, Table, InlineTable)):
        for name, value in cast(dict[str, Any], node).items():
            if name in {"start", "end"}:
                if isinstance(value, DateTime):
                    _check_timestamp(value.as_string())
                elif isinstance(value, str):
                    _check_timestamp(value)
            _check_bounds(value)
    elif isinstance(node, (AoT, list)):
        for item in cast(list[Any], node):
            _check_bounds(item)


def check_bounds(text: str) -> None:
    try:
        _check_bounds(tomlkit.parse(text))
    except (ValueError, RecursionError, TOMLKitError) as error:
        raise HTTPException(422, "Check TOML syntax in the source editor.") from error


def validate_edit(family: Family, text: str) -> None:
    if (
        len(text.encode()) > MAX_BYTES
        or SENSITIVE.search(text)
        or text != safe_text(text, multiline=True)
    ):
        raise HTTPException(422, "Use a bounded TOML recipe without credentials.")
    try:
        check_bounds(text)
        value = tomllib.loads(text)
        if family == "pipeline":
            PipelineRecipe.model_validate(value)
        elif family == "acquisition":
            AcquisitionConfig.model_validate(value)
        elif family == "normalize":
            if "archive_pins" in value:
                ExactRecipe.model_validate(value)
            else:
                NormalizationRecipe.model_validate(value)
        elif family == "merge":
            if "dataset_ids" in value:
                merge.Recipe.model_validate(value)
            else:
                config_filename(DerivedRecipe.model_validate(value).selection.source)
        elif family == "convert":
            source = conversion.Recipe.model_validate(value).source
            if isinstance(source, conversion.Source):
                config_filename(source.reference)
        elif family == "registration":
            Registration.model_validate(value)
        else:
            ImportConfig.model_validate(value)
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        field = ".".join(map(str, first["loc"])) or "Recipe"
        raise HTTPException(422, safe_text(f"{field} · {first['msg']}")[:300]) from error
    except (ValueError, FinThesisError) as error:
        raise HTTPException(422, "Invalid TOML or unmanaged upstream reference.") from error


def save(paths: ProjectPaths, family: Family, name: str, version: str, text: str) -> dict[str, str]:
    source = read_source(paths, family, name, create=not version)
    validate_edit(family, text)
    if family in {"import", "registration", "convert"}:
        # External sources and checked conversion bindings can only originate locally.
        # Never turn the web form into an arbitrary source path selector.
        if not version:
            raise HTTPException(409, "Create the source binding locally first.")
        before = tomllib.loads(source.submitted.decode())
        after = tomllib.loads(text)
        for key in ("source", "root", "files", "patterns", "inputs", "binding"):
            if before.get(key) != after.get(key):
                raise HTTPException(409, "Change external file bindings in the local editor.")
    if version:
        if version != source.digest:
            raise HTTPException(409, "Recipe changed. Reload before saving.")
        with recipe_writer(source.path):
            replace_reviewed(source.path, source.submitted, text)
    else:
        publish_new(source.path, text)
    return {"name": name, "version": hashlib.sha256(text.encode()).hexdigest()}


def form(text: str, changes: dict[str, str]) -> dict[str, object]:
    """Edit only simple field values. Preserve comments and all other TOML options."""
    if len(text.encode()) > MAX_BYTES or SENSITIVE.search(text):
        raise HTTPException(422, "Use a bounded TOML recipe without credentials.")
    fields: list[dict[str, str]] = []
    remaining = set(changes)

    def visit(node: Any, prefix: str = "") -> None:
        if len(fields) >= 48:
            return
        if isinstance(node, AoT):
            for index in range(min(len(node), 48)):
                visit(node[index], f"{prefix}{index + 1}.")
        elif isinstance(node, (tomlkit.TOMLDocument, Table, InlineTable)):
            for name in tuple(cast(dict[str, Any], node)):
                if not re.fullmatch(r"[a-z][a-z_0-9]*", name):
                    continue
                value = node[name]
                key = prefix + name
                if isinstance(value, (Table, InlineTable, AoT)):
                    visit(value, key + ".")
                elif (
                    name
                    in {
                        "start",
                        "end",
                        "start_ns",
                        "end_ns",
                        "exchange",
                        "instrument_type",
                        "market_category",
                        "identifier",
                        "data_type",
                        "ranking_policy",
                        "target_quote",
                        "source_key",
                        "max_files",
                    }
                    and isinstance(value, (str, int, datetime))
                    and len(fields) < 48
                ):
                    if key in changes:
                        raw = changes[key]
                        remaining.remove(key)
                        try:
                            if name in {"start", "end"}:
                                _check_timestamp(raw)
                            if isinstance(value, datetime):
                                edited = datetime.fromisoformat(raw)
                                if edited.tzinfo is None:
                                    raise ValueError
                                node[name] = edited
                            elif isinstance(value, int):
                                node[name] = int(raw)
                            else:
                                node[name] = raw
                        except ValueError as error:
                            raise HTTPException(
                                422, f"Check the timestamp or number in {key}."
                            ) from error
                    fields.append({"key": key, "value": str(node[name])})

    try:
        document = tomlkit.parse(text)
        _check_bounds(document)
        visit(document)
        if remaining:
            raise HTTPException(409, "Refresh the form for the current recipe.")
        return {"text": tomlkit.dumps(document) if changes else text, "fields": fields}
    except (ValueError, RecursionError, TOMLKitError) as error:
        raise HTTPException(422, "Check TOML syntax in the source editor.") from error
