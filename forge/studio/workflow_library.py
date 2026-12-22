"""Reversible lifecycle operations limited to named, managed recipes."""

from functools import partial
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.historical.archives.storage.files import disk
from forge.historical.authoring import publish_new, recipe_writer
from forge.historical.recipe_dependencies import inspect_references
from forge.shared.config import deletion
from forge.startup.context import ApplicationContext
from forge.studio import operation_recipes as recipes

type Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}$")]


class Saved(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    family: recipes.Family
    name: Name
    version: str = Field(pattern=r"^[a-f0-9]{64}$")


class Revision(Saved):
    action: Literal["duplicate", "review", "archive"]
    destination: Name | None = None


class Restore(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    family: recipes.Family
    slot: str = Field(pattern=r"^[a-f0-9]{32}$")
    name: Name


def library(family: recipes.Family) -> deletion.RecipeFamily:
    if family == "convert":
        return "conversion"
    if family == "normalize":
        return "normalization"
    return family


def checked(context: ApplicationContext, body: Saved) -> recipes.Source:
    source = recipes.read_source(context.paths, body.family, body.name)
    if body.version != source.digest:
        raise HTTPException(409, "Recipe changed. Refresh the managed copy and review it again.")
    return source


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/recipe-library")
    paths = context.paths

    @routes.post("/revise")
    async def revise(body: Revision) -> dict[str, object]:
        def apply() -> dict[str, object]:
            if body.action == "duplicate":
                if not body.destination:
                    raise HTTPException(422, "Enter a new recipe name.")
                initial = checked(context, body)
                with recipe_writer(initial.path):
                    source = checked(context, body)
                    text = source.submitted.decode()
                    recipes.validate_edit(body.family, text)
                    target = recipes.read_source(paths, body.family, body.destination, create=True)
                    publish_new(target.path, text)
                return {"status": "duplicated", "name": body.destination}

            source = checked(context, body)
            family = library(body.family)
            result = deletion.delete_recipe(
                paths,
                family,
                body.name,
                apply=body.action == "archive",
                expected_path=source.path,
                expected_sha256=source.digest,
                dependencies=partial(inspect_references, paths, family),
            )
            deps = result.dependencies
            return {
                "status": result.status,
                "name": result.name,
                "references": [file.name for file in deps.references],
                "executions": [file.parent.name for file in deps.executions],
                "unreadable": [file.name for file in deps.unreadable],
            }

        return await disk(apply)

    @routes.get("/archives/{family}")
    async def archives(family: recipes.Family) -> list[dict[str, str]]:
        def inventory() -> list[dict[str, str]]:
            return [
                {"name": item.stem, "slot": item.parent.name}
                for item in deletion.archived_recipes(paths, library(family))
                if item.resolve() == item and not recipes.SENSITIVE.search(item.name)
            ]

        return await disk(inventory)

    @routes.post("/restore")
    async def restore(body: Restore) -> dict[str, str]:
        def apply() -> dict[str, str]:
            directory = recipes.library(paths, body.family)
            item = directory / ".archive" / body.slot / (body.name + ".toml")
            restored = deletion.restore_recipe(paths, library(body.family), item)
            return {"name": restored.stem}

        return await disk(apply)

    return routes
