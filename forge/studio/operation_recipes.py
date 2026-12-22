"""Resolve only named managed recipes, preserving original TOML bytes through review."""

import copy
import hashlib
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import tomlkit
from fastapi import HTTPException
from pydantic import ValidationError
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT, InlineTable, Table

from forge.application.actions import WORKFLOW_CONTROLS
from forge.historical.archives.templates import ACQUISITION_TEMPLATE
from forge.historical.authoring import publish_new, recipe_writer, replace_reviewed
from forge.historical.merge import service as merge
from forge.historical.normalization.config import (
    PreparationRequest,
)
from forge.shared.config.library import config_filename, list_config_names, resolve_config_file
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text
from forge.workflows import models
from forge.workflows.models import FAMILIES as FAMILIES
from forge.workflows.models import SENSITIVE as SENSITIVE
from forge.workflows.models import Family as Family

TEMPLATES: dict[Family, str] = {
    "pipeline": ACQUISITION_TEMPLATE.replace("version = 1", "version = 2", 1),
    "acquisition": ACQUISITION_TEMPLATE,
    "normalize": ACQUISITION_TEMPLATE,
    "merge": merge.TEMPLATE,
}
MAX_BYTES = 131072
# Generic settings listed for editing. Requests are always returned complete.
MAX_FIELDS = 256
EDITABLE = frozenset(
    """start end start_ns end_ns exchange instrument_type market_category identifier data_type
    ranking_policy target_quote source_key max_files max_staleness_ns max_hops path_policy
    timeline_ordering reference_publication_id archive_id instrument_id task_id job_id dataset_id
    content_type product provider provenance content profile instrument workers memory_limit_mb
    max_open_files ranking_snapshot temporal_policy feed""".split()
)


def _table(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _items(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _assign(node: Any, name: str, key: str, raw: str) -> None:
    value = node[name]
    try:
        if name in {"start", "end"}:
            models.check_timestamp(raw)
        if isinstance(value, datetime):
            edited = datetime.fromisoformat(raw)
            if edited.tzinfo is None:
                raise ValueError
            node[name] = edited
        elif isinstance(value, int):
            node[name] = int(raw)
        else:
            node[name] = raw
    except models.WorkflowError as error:
        raise HTTPException(422, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, f"Check the timestamp or number in {key}.") from error


def _scalar_fields(document: Any, changes: dict[str, str]) -> list[dict[str, str]]:
    """Every editable scalar, applying ``changes`` on the way. Nothing is omitted."""
    source = _table(document.unwrap().get("source"))
    publication = bool(source.get("registry_publication_id"))
    found: list[dict[str, str]] = []
    remaining = set(changes)

    def visit(node: Any, prefix: str = "") -> None:
        if isinstance(node, AoT):
            for index in range(len(node)):
                visit(node[index], f"{prefix}{index + 1}.")
        elif isinstance(node, (tomlkit.TOMLDocument, Table, InlineTable)):
            for name in tuple(cast(dict[str, Any], node)):
                if not re.fullmatch(r"[a-z][a-z_0-9]*", name):
                    continue
                value = node[name]
                key = prefix + name
                if key == "archive_pins" or (publication and key in {"source", "interval"}):
                    continue
                if isinstance(value, (Table, InlineTable, AoT)):
                    visit(value, key + ".")
                elif name in EDITABLE and isinstance(value, (str, int, datetime)):
                    if key in changes:
                        remaining.remove(key)
                        _assign(node, name, key, changes[key])
                    found.append({"key": key, "value": str(node[name])})

    visit(document)
    if remaining:
        raise HTTPException(409, "Refresh the form for the current recipe.")
    return found


def _requests(contents: dict[str, Any]) -> list[dict[str, object]]:
    """Every configured market request, numbered as removal expects."""
    result: list[dict[str, object]] = []
    for index, value in enumerate(_items(contents.get("requests")), 1):
        item = _table(value)
        scope = _table(item.get("scope"))
        names = ("exchange", "market_category", "instrument_type", "data_type")
        result.append(
            {
                "index": index,
                **{name: str(item.get(name, "")) for name in names},
                "scope_kind": str(scope.get("kind", "instrument")),
                "identifier": str(scope.get("identifier", "")),
            }
        )
    return result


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


def check_bounds(text: str) -> None:
    try:
        models.check_bounds(text)
    except models.WorkflowError as error:
        raise HTTPException(422, str(error)) from error


def validate_edit(family: Family, text: str) -> None:
    if (
        len(text.encode()) > MAX_BYTES
        or SENSITIVE.search(text)
        or text != safe_text(text, multiline=True)
    ):
        raise HTTPException(422, "Use a bounded TOML recipe without credentials.")
    try:
        model = models.parse_model(family, text)
        if isinstance(model, PreparationRequest) and model.output is not None:
            raise HTTPException(
                422, "Keep managed output locations when editing explicit preparations."
            )
    except models.WorkflowError as error:
        raise HTTPException(422, str(error)) from error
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
        # Source selection requires the dedicated, reviewed binding actions.
        if not version:
            raise HTTPException(409, "Create the source binding first.")
        before = tomllib.loads(source.submitted.decode())
        after = tomllib.loads(text)
        if family == "registration":
            original = models.RegistrationRecipe.model_validate(before)
            updated = models.RegistrationRecipe.model_validate(after)
            changed = original.source.root != updated.source.root or [
                (group.files, group.patterns) for group in original.inputs
            ] != [(group.files, group.patterns) for group in updated.inputs]
        else:
            changed = any(
                before.get(key) != after.get(key)
                for key in ("source", "root", "files", "patterns", "binding")
            )
        if changed:
            raise HTTPException(409, "Review file or publication changes in the source selector.")
    if version:
        if version != source.digest:
            raise HTTPException(409, "Recipe changed. Reload before saving.")
        with recipe_writer(source.path):
            replace_reviewed(source.path, source.submitted, text)
    else:
        publish_new(source.path, text)
    return {"name": name, "version": hashlib.sha256(text.encode()).hexdigest()}


def _append_request(document: Any, append: Any, *, skip_duplicates: bool = False) -> bool:
    """Append one request cloned from the first, preserving its other options.

    The clone keeps comments-free structure, scope kind and any extra keys
    (for example source_options) from the existing request, then replaces
    only the identity fields. Exact duplicates on identity plus data type
    are rejected; the same instrument with a different data type is allowed.
    With ``skip_duplicates`` (combined additions) an existing equivalent
    request is skipped instead of failing, so the batch stays atomic.
    Returns whether a request was added.
    """
    if not isinstance(document.get("requests"), AoT):
        document["requests"] = tomlkit.aot()
    # tomlkit containers are untyped.
    requests: Any = document["requests"]
    if not len(requests):
        # First request in an empty draft: build it from the append fields
        # instead of cloning a nonexistent template request.
        entry = tomlkit.table()
        entry["exchange"] = append.exchange
        entry["instrument_type"] = append.instrument_type
        entry["market_category"] = append.market_category
        entry["data_type"] = append.data_type
        scope = tomlkit.table()
        scope["kind"] = "instrument"
        scope["identifier"] = append.identifier
        entry["scope"] = scope
        requests.append(entry)
        return True
    key = (
        append.exchange,
        append.instrument_type,
        append.market_category,
        "instrument",
        append.identifier,
        append.data_type,
    )
    for item in cast(list[Any], requests):
        existing = _table(item)
        scope = _table(existing.get("scope"))
        if (
            scope
            and (
                existing.get("exchange"),
                existing.get("instrument_type"),
                existing.get("market_category"),
                scope.get("kind", "instrument"),
                scope.get("identifier"),
                existing.get("data_type"),
            )
            == key
        ):
            if skip_duplicates:
                return False
            raise HTTPException(
                409,
                f"{append.exchange} {append.identifier} ({append.data_type}) is already configured.",
            )
    clone = copy.deepcopy(requests[0])
    clone["exchange"] = append.exchange
    clone["instrument_type"] = append.instrument_type
    clone["market_category"] = append.market_category
    clone["data_type"] = append.data_type
    scope: Any = clone.get("scope")
    if not isinstance(scope, (Table, InlineTable)):
        raise HTTPException(422, "The first request has no instrument scope to extend.")
    scope["kind"] = "instrument"
    scope["identifier"] = append.identifier
    requests.append(clone)
    return True


def form(
    text: str,
    changes: dict[str, str],
    append: Any | None = None,
    remove: list[int] | None = None,
) -> dict[str, object]:
    """Edit only simple field values. Preserve comments and all other TOML options."""
    if len(text.encode()) > MAX_BYTES or SENSITIVE.search(text):
        raise HTTPException(422, "Use a bounded TOML recipe without credentials.")
    try:
        document = tomlkit.parse(text)
        check_bounds(text)
        if remove:
            if not isinstance(cast(dict[str, Any], document).get("requests"), AoT):
                raise HTTPException(422, "This recipe has no requests to remove.")
            requests = cast(list[Any], document["requests"])
            for index in sorted(set(remove), reverse=True):
                if not 1 <= index <= len(requests):
                    raise HTTPException(422, f"Request {index} does not exist.")
                del requests[index - 1]
        _scalar_fields(document, changes)
        appended = 0
        skipped: list[str] = []
        if append is not None:
            appends = cast(list[Any], append if isinstance(append, list) else [append])
            for item in appends:
                if _append_request(document, item, skip_duplicates=len(appends) > 1):
                    appended += 1
                else:
                    skipped.append(item.data_type)
        contents = document.unwrap()

        # Describe the resulting document, after removals, changes and additions.
        generic = [
            field
            for field in _scalar_fields(document, {})
            if not field["key"].startswith("requests.")
        ]
        shown = [field for field in generic if field["key"].startswith("interval.")]
        others = [field for field in generic if not field["key"].startswith("interval.")]
        shown += others[: MAX_FIELDS - len(shown)]

        def entries(key: str) -> list[dict[str, Any]]:
            return [_table(item) for item in _items(contents.get(key)) if _table(item)]

        selection = contents.get("selection")
        derived = _table(selection)
        ids = derived.get("publication_ids")
        publication = _table(contents.get("source")).get("registry_publication_id")
        return {
            "text": tomlkit.dumps(document) if changes or append is not None or remove else text,
            "appended": appended if append is not None else None,
            "skipped": skipped if append is not None else None,
            "derivedSource": derived.get("source")
            if isinstance(derived.get("source"), str)
            else None,
            "approved": [str(item) for item in cast(list[object], ids)]
            if isinstance(ids, list)
            else [],
            "sourcePublication": str(publication) if publication else None,
            "registeredGroups": [str(group.get("instrument", "")) for group in entries("inputs")],
            "pinned": "selection_sha256" in contents or "archive_pins" in contents,
            "fields": shown,
            "omittedFields": len(generic) - len(shown),
            "requests": _requests(contents),
            "archives": [str(item.get("archive_id")) for item in entries("archive_pins")],
            "files": [str(item) for item in contents.get("dataset_ids", [])]
            if isinstance(contents.get("dataset_ids"), list)
            else [],
            "conversion": "convert" in contents or "conversion" in contents,
        }
    except (ValueError, RecursionError, TOMLKitError) as error:
        raise HTTPException(422, "Check TOML syntax in the source editor.") from error
