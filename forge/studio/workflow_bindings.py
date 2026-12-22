"""Rebind saved sources only after an exact, registry-scoped preview."""

import hashlib
import json
import tomllib
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import tomlkit
from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.datasets.query import DatasetRequest, browse
from forge.historical.archives.storage.files import disk
from forge.historical.authoring import RecipeBusyError, recipe_writer, replace_reviewed
from forge.historical.conversion.discovery import discover
from forge.historical.conversion.evidence import inspect_publication_source
from forge.historical.conversion.planning import references
from forge.historical.conversion.recipes import PublicationSource, Recipe
from forge.historical.imports.models import ImportConfig, freeze_inputs
from forge.historical.registration import models as registration
from forge.historical.registration import service
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import datasets, imports
from forge.studio import operation_recipes as recipes
from forge.studio.workflow_library import Saved, checked


class Rebind(Saved):
    keys: list[Annotated[str, Field(min_length=1, max_length=180)]] = Field(
        min_length=1, max_length=32
    )
    folder: str = "inbox"
    group: int = Field(default=0, ge=0)
    append: bool = False
    replace_interval: bool = False
    digest: imports.Digest | None = None


async def publication(context: ApplicationContext, key: str) -> int:
    row, _, registry = await datasets.lookup(context, key)
    if (
        row.stage != "Merged"
        or not row.publication
        or registry != await selected_registry_id(context.paths.root)
    ):
        raise HTTPException(409, "Choose a merged publication in the active registry.")
    return int(row.publication)


async def check_external(context: ApplicationContext, data: dict[str, Any]) -> None:
    recipe = Recipe.model_validate(data)
    if not isinstance(recipe.source, PublicationSource):
        return
    try:
        found = await discover(context.paths, recipe, recipe.source)
        if found["blockers"] or not found["sources"]:
            raise HTTPException(
                422, "Resolve the source publication blockers before changing references."
            )
        if recipe.selection_policy(recipe.version).mode == "manual":
            references(
                found["sources"][0], found["external_reference"], recipe.reference_stream_ids
            )
    except FinThesisError as exc:
        raise HTTPException(
            422,
            "Choose a distinct trade-only publication with eligible observed streams in the source instrument namespace.",
        ) from exc


async def check_reference(
    context: ApplicationContext, text: str, key: str, external: str | None, streams: list[str]
) -> None:
    """Check selected trade membership before proposing a reference change."""
    identity = await publication(context, key)
    data = tomllib.loads(text)
    source = data.get("source", {})
    original = source.get("registry_publication_id")
    if external:
        if int(external) != identity or identity == original:
            raise HTTPException(409, "The external publication changed.")
        if original:
            await check_external(context, data)
            return
    elif original != identity:
        raise HTTPException(409, "Review the reference publication again.")
    available = await browse(context.paths, DatasetRequest("streams", publication_id=identity))
    if external and available["file"].get("data_type") not in {"trade", "trades"}:
        raise HTTPException(409, "External references require a trade-only publication.")
    choices = {
        item["stream_id"]
        for item in available["streams"]
        if item.get("kind") in {"trade", "trades"} and isinstance(item.get("stream_id"), str)
    }
    if not choices or not set(streams) <= choices:
        raise HTTPException(409, "Select eligible trade streams from this publication.")


async def convert(
    context: ApplicationContext, body: Rebind, source: recipes.Source
) -> tuple[str, object]:
    if body.append or len(body.keys) != 1 or body.group:
        raise HTTPException(422, "Choose one replacement merged publication.")
    identity = await publication(context, body.keys[0])
    binding = await inspect_publication_source(context.paths, identity)
    doc: Any = tomlkit.parse(source.submitted.decode())
    if doc["source"].get("registry_id") != binding.registry_id:
        raise HTTPException(409, "Choose a publication-bound conversion in the original registry.")
    if str(identity) == str(doc["source"].get("registry_publication_id")):
        raise HTTPException(409, "The recipe already uses this publication.")
    if not body.replace_interval and doc["interval"].unwrap() != binding.interval.model_dump():
        raise HTTPException(
            409, "The committed interval differs. Review whether to replace it too."
        )
    # Publication conversion always covers the complete committed interval.
    # Reference streams may belong to the old publication; validate before saving.
    doc["source"] = binding.model_dump(mode="json")
    doc["interval"] = binding.interval.model_dump(mode="json")
    if reference := doc.get("reference_publication_id"):
        if identity == reference:
            raise HTTPException(422, "Clear the external reference before selecting it as source.")
        await check_external(context, doc.unwrap())
    elif doc.get("reference_stream_ids"):
        await check_reference(
            context, tomlkit.dumps(doc), body.keys[0], None, list(doc["reference_stream_ids"])
        )
    return tomlkit.dumps(doc), None


async def recordings(
    context: ApplicationContext, body: Rebind, source: recipes.Source
) -> tuple[str, object]:
    paths = context.paths
    root, entries = await disk(imports.resolve_recordings, paths, body.folder, body.keys)
    doc: Any = tomlkit.parse(source.submitted.decode())
    declaration = body.family == "registration"
    descriptor: Any = doc["source"] if declaration else doc
    groups: list[Any] = doc["inputs"] if declaration else [doc]
    if body.group >= len(groups):
        raise HTTPException(409, "Refresh the declaration and select an existing input group.")
    previous = await disk(Path(str(descriptor["root"])).expanduser)
    if not previous.is_absolute():
        previous = paths.root / previous
    if root != previous and (body.append or len(groups) > 1):
        raise HTTPException(
            422, "To change directories, replace all files in a single-input declaration."
        )
    group = groups[body.group]
    names = [entry.name for entry in entries]
    if body.append:
        names = list(dict.fromkeys([*group.get("files", []), *names]))
    else:
        group.pop("patterns", None)
        descriptor["root"] = ".recordings" if declaration and body.folder == "inbox" else str(root)
    group["files"] = names
    text = tomlkit.dumps(doc)
    recipes.validate_edit(body.family, text)
    if declaration:
        result = await service.validate(
            registration.Recipe.model_validate(tomllib.loads(text)), paths
        )
        evidence = [result["inventory"], result["bindings"]]
    else:
        config = ImportConfig.model_validate(tomllib.loads(text))
        evidence = [asdict(item) for item in await disk(freeze_inputs, config)]
    await disk(imports.resolve_recordings, paths, body.folder, body.keys)
    return text, evidence


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter()

    @routes.post("/rebind")
    async def rebind(body: Rebind) -> dict[str, str]:
        if body.family not in {"convert", "registration", "import"}:
            raise HTTPException(422, "Choose a conversion or external data recipe.")
        initial = await disk(checked, context, body)
        try:
            with recipe_writer(initial.path):
                source = await disk(checked, context, body)
                recipes.validate_edit(body.family, source.submitted.decode())
                build = convert if body.family == "convert" else recordings
                try:
                    text, evidence = await build(context, body, source)
                except (FinThesisError, ValueError, OSError) as exc:
                    raise HTTPException(
                        422,
                        "Check publication eligibility or recording coverage, profile and specification.",
                    ) from exc
                recipes.validate_edit(body.family, text)
                registry = await selected_registry_id(context.paths.root)
                digest = hashlib.sha256(
                    json.dumps(
                        [registry, body.model_dump(exclude={"digest"}), text, evidence],
                        sort_keys=True,
                    ).encode()
                ).hexdigest()
                if body.digest is not None:
                    if body.digest != digest:
                        raise HTTPException(409, "This source changed after review. Preview again.")

                    def save() -> None:
                        if body.family != "convert":
                            imports.resolve_recordings(context.paths, body.folder, body.keys)
                        replace_reviewed(source.path, source.submitted, text)

                    await disk(save)
                return {
                    "digest": digest,
                    "text": text,
                    "version": hashlib.sha256(text.encode()).hexdigest(),
                }
        except RecipeBusyError as exc:
            raise HTTPException(409, str(exc)) from exc

    return routes
