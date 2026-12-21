"""Reproduce the exact saved recipe in a private, explicitly executed notebook."""

import json
import os
from contextlib import ExitStack
from textwrap import indent

from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.historical.archives.storage.files import disk
from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.database.connection import selected_registry_id
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import operation_recipes as recipes
from forge.studio.workflow_library import Name, Saved, checked


class Notebook(Saved):
    project: str = Field(pattern=r"^[a-f0-9-]{36}$")
    editor: Editor
    notebook: Name
    registry: str


def setup(context: ApplicationContext, body: Saved, registry: str) -> str:
    from forge.workflows.models import recipe_python

    text = checked(context, body).submitted.decode()
    recipes.validate_edit(body.family, text)
    return recipe_python(
        body.family, text, testing=context.testing, registry_id=registry, name=body.name
    ).rstrip()


def marimo(code: str) -> str:
    return f'''import marimo

__generated_with = "0.26.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    mo.md("""
    # Reproduce a historical workflow

    Review the recipe and registry first. Planning may contact providers.
    Execution can download archives, run the Engine and write registry records.
    Open existing publications with MarketData to analyze them without rerunning.
    """)
    return


@app.cell
def _():
{indent(code, "    ")}
    return ft, recipe


@app.cell
def _(mo, recipe):
    review = mo.ui.run_button(label="Plan workflow")
    review
    return (review,)


@app.cell
async def _(mo, recipe, review):
    mo.stop(not review.value)
    plan = await recipe.plan()
    plan
    return (plan,)


@app.cell
def _(mo, plan):
    execute = mo.ui.run_button(label="Run reviewed workflow")
    execute
    return (execute,)


@app.cell
async def _(execute, mo, recipe):
    mo.stop(not execute.value)
    result = await recipe.run()
    result
    return (result,)


if __name__ == "__main__":
    app.run()
'''


def jupyter(code: str) -> str:
    cells: list[dict[str, object]] = [
        {
            "id": "review",
            "cell_type": "markdown",
            "metadata": {},
            "source": "# Reproduce a historical workflow\n\nPlanning can contact providers. Inspect the plan before enabling the final cell. Execution may download archives and write files and registry records.",
        }
    ]
    for key, source in (
        ("recipe", code),
        ("plan", "plan = await recipe.plan()\nplan"),
        (
            "execute",
            "# Uncomment after reviewing the plan.\n# result = await recipe.run()\n# result",
        ),
    ):
        cells.append(
            {
                "id": key,
                "cell_type": "code",
                "metadata": {},
                "source": source,
                "outputs": [],
                "execution_count": None,
            }
        )
    return (
        json.dumps(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
                "cells": cells,
            },
            indent=2,
        )
        + "\n"
    )


def publish(context: ApplicationContext, body: Notebook) -> dict[str, str]:
    with WorkspaceOwnership(context.paths), ExitStack() as stack:
        project = projects.resolve(context.paths, body.project)
        if project.id != body.project:
            raise HTTPException(409, "Choose the current project again.")
        projects.validate_name(body.notebook)
        code = setup(context, body, body.registry)
        content = marimo(code) if body.editor == "marimo" else jupyter(code)
        filename = body.notebook + (".py" if body.editor == "marimo" else ".ipynb")
        fd = projects.checked_directory(stack, project)
        try:
            os.mkdir("notebooks", dir_fd=fd)
        except FileExistsError:
            pass
        folder = os.open("notebooks", os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
        stack.callback(os.close, folder)
        try:
            projects.publish_exclusive(folder, filename, content)
        except FileExistsError as error:
            raise HTTPException(409, "Choose a new notebook name.") from error
        return {"notebook": "notebooks/" + filename}


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/recipe-library")

    @routes.post("/python")
    async def python(body: Saved) -> dict[str, str]:
        registry = await selected_registry_id(context.paths.root)
        return {"code": await disk(setup, context, body, registry), "registry": registry}

    @routes.post("/notebook")
    async def notebook(body: Notebook) -> dict[str, str]:
        if body.registry != await selected_registry_id(context.paths.root):
            raise HTTPException(409, "Registry changed. Review the workflow again.")
        return await disk(publish, context, body)

    return routes
