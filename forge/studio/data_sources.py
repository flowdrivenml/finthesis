"""The one list of data sources, and the notebook for OpenBB.

``data_sources.json`` is read by this module and by the Studio pages, so a new
source is one entry there. A data type says ``works`` only when the historical
downloader accepts it; a test compares the two.
"""

import json
import os
from contextlib import ExitStack, suppress
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import environments as env
from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext

FILE = Path(__file__).with_name("data_sources.json")
IMPORT = "from openbb import obb"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataType(Strict):
    name: str
    about: str


class Offered(Strict):
    type: str
    status: Literal["works", "later"]


class Source(Strict):
    id: str = Field(pattern=r"^[a-z0-9]+$")
    name: str
    about: str
    website: str = Field(pattern=r"^https://")
    terms: str
    access: Literal["free", "key", "paid"]
    tag: Literal["", "Later", "Paid"]
    data: list[Offered]


class Provider(Strict):
    name: str
    about: str
    website: str = Field(pattern=r"^https://")
    key: Literal["Free", "Free key needed", "Token optional"]


class Group(Strict):
    name: str
    sources: list[Provider]


class Catalogue(Strict):
    types: dict[str, DataType]
    sources: list[Source]
    openbb: list[Group]


@lru_cache(maxsize=1)
def catalogue() -> Catalogue:
    return Catalogue.model_validate_json(FILE.read_bytes())


class OpenBBNotebook(Strict):
    project: UUID
    name: str = Field(min_length=1, max_length=64)
    editor: Editor = "marimo"
    environment: str = Field(min_length=1, max_length=36)


class OpenBBStarted(BaseModel):
    notebook: str


def _content(editor: Editor) -> str:
    if editor == "marimo":
        return (
            "import marimo\n\napp = marimo.App()\n\n\n"
            f"@app.cell\ndef _():\n    {IMPORT}\n\n    return (obb,)\n\n\n"
            'if __name__ == "__main__":\n    app.run()\n'
        )
    cell: dict[str, object] = {
        "id": "openbb",
        "cell_type": "code",
        "metadata": {},
        "source": IMPORT,
        "execution_count": None,
        "outputs": [],
    }
    notebook: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [cell],
    }
    return json.dumps(notebook, indent=2) + "\n"


def create(context: ApplicationContext, body: OpenBBNotebook) -> str:
    """A new notebook with the one import, using the environment that has OpenBB."""
    paths = context.paths
    projects.validate_name(body.name)
    project = projects.resolve(paths, str(body.project))
    installed = {p.name.lower() for p in env.details(paths, body.environment).packages}
    if "openbb" not in installed:
        raise FinThesisError("Install OpenBB in that environment first.")
    name = body.name + (".py" if body.editor == "marimo" else ".ipynb")
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=folder)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        try:
            projects.publish_exclusive(inside, name, _content(body.editor))
        except FileExistsError:
            raise FinThesisError("A notebook with this name already exists.") from None
    env.assign(paths, project, body.environment, "notebooks/" + name)
    return name


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/data-sources")

    @api.post("/openbb/notebook")
    def openbb(body: OpenBBNotebook) -> OpenBBStarted:
        try:
            with WorkspaceOwnership(context.paths):
                return OpenBBStarted(notebook=create(context, body))
        except FinThesisError as error:
            raise HTTPException(409, str(error)) from None

    return api
