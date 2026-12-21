"""Compose drafts from archive capabilities and exact registry-authorized selections."""

import tomllib
from dataclasses import asdict
from typing import Annotated, Any, Literal

import tomlkit
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from tomlkit.items import AoT, Array

from forge.historical.archives.config import ArchiveRequest
from forge.historical.archives.selection import request_key
from forge.historical.archives.sources.capabilities import source_capabilities
from forge.historical.archives.sources.exchanges import validate_request
from forge.historical.archives.storage.files import disk
from forge.historical.authoring import request_addition
from forge.historical.merge import service as merge
from forge.historical.merge.config import DerivedRecipe, Selection
from forge.historical.normalization.batch import inspect_exact_archives
from forge.historical.normalization.config import ExactArchive, ExactRecipe, NormalizationRecipe
from forge.historical.normalization.prerequisites import prerequisites
from forge.shared.config.toml import append_entry, dumps
from forge.shared.database.connection import pinned_registry, selected_registry_id
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import datasets, workflow_bindings
from forge.studio import operation_recipes as recipes
from forge.studio.workflow_library import Saved, checked

type Text = Annotated[str, Field(min_length=1, max_length=recipes.MAX_BYTES)]
type RowKey = Annotated[str, Field(min_length=1, max_length=180)]


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    family: recipes.Family
    text: Text


class Requests(Draft):
    action: Literal["add", "replace", "remove"]
    requests: list[ArchiveRequest] = Field(default_factory=list[ArchiveRequest], max_length=256)
    index: int | None = Field(default=None, ge=0)


class Inputs(Draft):
    keys: list[RowKey] = Field(max_length=128)
    append: bool = False
    remove: int | None = Field(default=None, ge=0)
    whole: bool = False
    derived: bool = False
    resolve_specifications: bool = False


class References(Draft):
    target: str = Field(pattern=r"^[A-Z0-9]{1,32}$")
    mode: Literal["automatic", "manual"]
    streams: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(max_length=128)
    publication: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")
    enabled: bool = True
    key: RowKey | None = None


def draft(family: recipes.Family, text: str) -> dict[str, str]:
    recipes.validate_edit(family, text)
    return {"text": text}


def change_requests(body: Requests) -> dict[str, str]:
    if body.family not in ("acquisition", "normalize", "pipeline"):
        raise HTTPException(422, "Choose an archive-based recipe.")
    recipes.validate_edit(body.family, body.text)
    document = tomlkit.parse(body.text)
    items = document["requests"] if "requests" in document else None
    if not isinstance(items, (AoT, Array)):
        raise HTTPException(422, "Choose an archive request recipe.")
    if body.action == "remove":
        if body.index is None or body.index >= len(items) or len(items) == 1:
            raise HTTPException(422, "Keep at least one request.")
        del items[body.index]
    elif not body.requests:
        raise HTTPException(422, "Choose one or more requests.")
    elif body.action == "add" and body.family != "normalize":
        text, additions = request_addition(
            body.text.encode(), tuple(body.requests), pipeline=body.family == "pipeline"
        )
        if not additions:
            raise HTTPException(409, "These requests are already in the recipe.")
        return draft(body.family, text)
    else:
        if body.action == "replace":
            document["requests"] = items = tomlkit.aot()
        keys: set[str] = (
            {
                request_key(item)
                for item in NormalizationRecipe.model_validate(tomllib.loads(body.text)).requests
                if not item.source_key
            }
            if body.action == "add"
            else set()
        )
        for request in body.requests:
            validate_request(request)
            key = request_key(request)
            if key not in keys:
                append_entry(items, request.model_dump(exclude_none=True), ("requests",))
                keys.add(key)
    return draft(body.family, tomlkit.dumps(document))


def references(body: References) -> dict[str, str]:
    if body.family not in ("pipeline", "convert"):
        raise HTTPException(422, "Choose a conversion or pipeline recipe.")
    recipes.validate_edit(body.family, body.text)
    doc = tomlkit.parse(body.text)
    if body.family == "pipeline" and not body.enabled:
        if "convert" in doc:
            del doc["convert"]
        return draft(body.family, tomlkit.dumps(doc))
    node: Any = doc
    if body.family == "pipeline":
        if "convert" not in doc:
            doc["convert"] = {"max_staleness_ns": 60_000_000_000}
        node = doc["convert"]
        node["target_quote"] = body.target
    else:
        node["conversion"]["target_quote"] = body.target
    node.pop("reference_publication_id", None)
    node.pop("reference_stream_ids", None)
    node["reference_selection"] = {"mode": body.mode}
    if body.mode == "manual":
        node["reference_stream_ids"] = body.streams
    if body.publication:
        node["reference_publication_id"] = int(body.publication)
    return draft(body.family, tomlkit.dumps(doc))


def derive(context: ApplicationContext, body: Saved) -> dict[str, str]:
    source = checked(context, body).submitted.decode()
    recipes.validate_edit(body.family, source)
    if body.family == "acquisition":
        return draft("normalize", source)
    if body.family != "normalize":
        raise HTTPException(422, "Select an acquisition or normalization recipe.")
    if "requests" not in tomllib.loads(source):
        raise HTTPException(422, "For an exact preparation choose registered normalized inputs.")
    recipe = NormalizationRecipe.model_validate(tomllib.loads(source))
    derived = DerivedRecipe(
        version=1, interval=recipe.interval, selection=Selection(source=body.name)
    )
    return draft("merge", dumps(derived.model_dump(exclude_none=True)))


async def normalization(
    context: ApplicationContext, body: Inputs, registry: str, original: dict[str, Any]
) -> dict[str, str]:
    if not context.testing:
        raise HTTPException(422, "Exact raw archive selection requires the testing registry.")
    previous = (
        ExactRecipe.model_validate(original) if body.append or body.remove is not None else None
    )
    if previous and str(previous.registry_id) != registry:
        raise HTTPException(409, "Select archives from the original registry.")
    pins = {pin.archive_id: pin for pin in previous.archive_pins} if previous else {}
    if body.remove is not None:
        if body.remove >= len(pins):
            raise HTTPException(409, "Refresh the archive selection.")
        del pins[list(pins)[body.remove]]
    ids = list(pins)
    for key in body.keys:
        row, raw, current = await datasets.lookup(context, key)
        if row.stage != "Raw" or current != registry:
            raise HTTPException(409, "Choose current raw recordings.")
        ids.extend(int(str(item).removeprefix("local:")) for item in raw["archives"])
    if not ids:
        raise HTTPException(422, "Keep at least one archive.")
    selected = tuple(dict.fromkeys(ids))
    if body.resolve_specifications and body.keys:
        with WorkspaceOwnership(context.paths), pinned_registry(registry):
            await prerequisites(context.paths, context.settings.http, selected)
    current, evidence = await inspect_exact_archives(context.paths, selected)
    if current != registry:
        raise HTTPException(409, "Refresh the registry before binding archives.")
    for item in evidence:
        pin = ExactArchive.model_validate(
            {
                key: item[key]
                for key in ("archive_id", "selection_sha256", "profile_id", "profile_sha256")
            }
        )
        existing = pins.get(pin.archive_id)
        if existing and (
            existing.selection_sha256 != pin.selection_sha256
            or (existing.profile_id and existing != pin)
        ):
            raise HTTPException(409, "Archive revision or profile binding changed.")
        pins.setdefault(pin.archive_id, pin)
    recipe = ExactRecipe.model_validate(
        {
            "registry_id": registry,
            "archive_pins": list(pins.values()),
            "ranking_policy": original.get("ranking_policy", "turnover"),
        }
    )
    return draft("normalize", dumps(recipe.model_dump(mode="json", exclude_none=True)))


async def approvals(
    context: ApplicationContext, body: Inputs, registry: str, original: dict[str, Any]
) -> dict[str, str]:
    """Restrict discovery without changing the upstream recipe or its interval."""
    if body.append or body.whole or body.remove is not None or "selection" not in original:
        raise HTTPException(422, "Choose a source-derived merge recipe.")
    doc: Any = tomlkit.parse(body.text)
    selected: list[int] = []
    for key in body.keys:
        row, _, current = await datasets.lookup(context, key)
        if row.stage != "Normalized" or current != registry or not row.publication:
            raise HTTPException(409, "Choose current normalized publications.")
        selected.append(int(row.publication))
    if selected:
        doc["selection"]["publication_ids"] = list(dict.fromkeys(selected))
    else:
        doc["selection"].pop("publication_ids", None)
    return draft("merge", tomlkit.dumps(doc))


async def merging(
    context: ApplicationContext, body: Inputs, registry: str, original: dict[str, Any]
) -> dict[str, str]:
    paths = context.paths
    previous = (
        merge.Recipe.model_validate(original) if body.append or body.remove is not None else None
    )
    selected: dict[int, tuple[int, str, str | None]] = {}
    publications: list[int] = []
    files: list[int] = []
    if previous:
        if body.remove is not None and body.remove >= len(previous.dataset_ids):
            raise HTTPException(409, "Refresh the input list before removing a primary file.")
        if not previous.publication_ids or str(previous.registry_id) != registry:
            raise HTTPException(409, "Select a registry-bound publication recipe.")
        evidence = await merge.reviewed_inputs(
            paths, previous, previous.dataset_ids, registry, include_publication_ids=True
        )
        for index, item in enumerate(evidence):
            if index != body.remove:
                files.append(item["database_id"])
                publications.append(item["registry_publication_id"])
    for key in body.keys:
        row, raw, current = await datasets.lookup(context, key)
        if row.stage != "Normalized" or current != registry or not row.publication:
            raise HTTPException(409, "Choose current normalized publications.")
        publication = int(row.publication)
        publications.append(publication)
        if not body.whole:
            if not raw.get("primary_files") or not raw.get("stream"):
                raise HTTPException(409, "A selected stream lacks registered primary files.")
            for identity in raw["primary_files"]:
                scope = (publication, str(raw["stream"]), row.engine_publication)
                if selected.setdefault(identity, scope) != scope:
                    raise HTTPException(409, "Primary file contains conflicting stream membership.")
                files.append(identity)
    if not publications or (body.whole and previous):
        raise HTTPException(422, "Select one or more whole publications or an exact file subset.")
    recipe, details = await merge.publication_recipe(
        paths,
        list(dict.fromkeys(publications)),
        dataset_ids=None if body.whole else list(dict.fromkeys(files)),
        start_ns=previous.start_ns if previous else None,
        end_ns=previous.end_ns if previous else None,
        stream_ranks=previous.stream_ranks if previous else None,
        timeline_ordering=original.get("timeline_ordering"),
    )
    if str(recipe.registry_id) != registry:
        raise HTTPException(409, "The registry changed. Reopen the selection.")
    for item in details["inputs"]:
        if expected := selected.get(item["database_id"]):
            publication, stream, engine = expected
            if (
                (publication, stream) != (item["registry_publication_id"], item["stream_id"])
                or (engine and str(item["engine_id"]) != engine)
                or any(
                    member.get("stream_id") not in (None, stream)
                    for member in item.get("memberships", [])
                )
            ):
                raise HTTPException(
                    409, "A selected primary file contains additional or different streams."
                )
    return draft("merge", dumps(recipe.model_dump(mode="json", exclude_none=True)))


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/composer")
    routes.include_router(workflow_bindings.router(context))

    @routes.get("/capabilities")
    async def capabilities() -> list[dict[str, str]]:
        return [asdict(item) for item in await disk(source_capabilities)]

    @routes.post("/requests")
    async def requests(body: Requests) -> dict[str, str]:
        return await disk(change_requests, body)

    @routes.post("/references")
    async def conversion(body: References) -> dict[str, str]:
        result = await disk(references, body)
        if body.key:
            await workflow_bindings.check_reference(
                context, result["text"], body.key, body.publication, body.streams
            )
        return result

    @routes.post("/derive")
    async def upstream(body: Saved) -> dict[str, str]:
        return await disk(derive, context, body)

    @routes.post("/inputs")
    async def inputs(body: Inputs) -> dict[str, str]:
        derived = body.derived and body.family == "merge"
        if body.family not in ("normalize", "merge") or (
            not derived and not body.keys and body.remove is None
        ):
            raise HTTPException(422, "Choose raw or normalized inputs.")
        registry = await selected_registry_id(context.paths.root)
        await disk(recipes.validate_edit, body.family, body.text)
        original = tomllib.loads(body.text)
        if derived:
            return await approvals(context, body, registry, original)
        method = normalization if body.family == "normalize" else merging
        return await method(context, body, registry, original)

    return routes
