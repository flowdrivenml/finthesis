"""Notebooks that read a dataset, and whether they would read other files now."""

from __future__ import annotations

import hashlib
from collections.abc import Generator, Iterable
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ValidationError

from forge.datastore import reads
from forge.datastore.store import Store, StoreError
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


class MyRead(BaseModel):
    id: str
    project: str
    project_name: str
    notebook: str
    format: Literal["original", "standard"]
    # What a saved result, or an earlier run, read.
    files: int
    result: str | None
    use: Literal["same", "new"]
    # "This now reads 31 more days than the saved result.", or nothing.
    different: str
    # Files that are gone, and whether they can be had again.
    lost: str
    # Its cell reads the files without noting them. Only a new cell changes that.
    needs_cell: bool = False
    # Which dataset that cell would load.
    dataset: str = ""


class MyChoice(BaseModel):
    id: str
    project: UUID
    notebook: str
    use: Literal["same", "new"]


def _identity(note: reads.Read) -> str:
    return hashlib.sha256(note.key.encode()).hexdigest()[:16]


def said(store: Store, read: reads.Read, than: str = "the saved result") -> tuple[str, str]:
    """What is different now, and which files are gone."""
    try:
        dataset = store.load(read.name, read.kind)
        different = reads.compared(dataset, read, than)
        _, lost = reads.same(store.folder(read.kind, read.name), dataset, read.files)
    except StoreError:
        return f"{read.name} is no longer in My data.", ""
    return different, reads.explained(read.kind, lost)


def _here(project: projects.Project, notebook: str) -> bool:
    # An imported project keeps its notebooks in a folder of its own.
    return not notebook.startswith("notebooks/") or (project.directory / notebook).is_file()


def _notes(
    context: ApplicationContext, wanted: set[tuple[str, str]]
) -> Generator[tuple[projects.Project, reads.Notes, reads.Note]]:
    for project in projects.discover(context.paths, limit=512).projects:
        for notes in reads.every(project.directory):
            if _here(project, notes.notebook):
                for note in notes.reads:
                    if (note.kind, note.name) in wanted:
                        yield project, notes, note


def readers(context: ApplicationContext, wanted: Iterable[tuple[str, str]]) -> list[MyRead]:
    store = Store(context.paths)
    found: list[MyRead] = []
    for project, notes, note in _notes(context, set(wanted)):
        different, lost = said(store, note, note.than)
        found.append(
            MyRead(
                id=_identity(note),
                project=project.id,
                project_name=project.name,
                notebook=notes.notebook,
                format="original" if note.kind == "raw" else "standard",
                files=len(note.files),
                result=note.result,
                use=note.use,
                different=different,
                lost=lost,
            )
        )
    return found


def choose(context: ApplicationContext, body: MyChoice) -> None:
    """The same files as before, or from now on the new ones."""
    project = projects.resolve(context.paths, str(body.project))
    store = Store(context.paths)
    if not any(notes.notebook == body.notebook for notes in reads.every(project.directory)):
        raise FinThesisError("That notebook has read nothing yet.")
    with reads.changing(project.directory, body.notebook) as notes:
        note = next((n for n in notes.reads if _identity(n) == body.id), None)
        if note is None:
            raise FinThesisError("That notebook reads something else now. Look again.")
        dataset = store.load(note.name, note.kind)
        if body.use == "same":
            _, lost = reads.same(store.folder(note.kind, note.name), dataset, note.files)
            if lost:
                raise FinThesisError(reads.explained(note.kind, lost))
        elif reads.compared(dataset, note):
            # From here on the notebook is compared with these. A saved result keeps its own.
            note.files = reads.now(dataset, note)
            note.result = None
        note.use = body.use


# Saved results


def of_result(payload: dict[str, Any]) -> list[reads.Read]:
    try:
        return [reads.Read.model_validate(item) for item in payload.get("data", [])]
    except ValidationError:
        return []


def notebook_of(payload: dict[str, Any]) -> str | None:
    names = (key.removeprefix("project/") for key in payload["evidence_at_preparation"])
    return next((name for name in names if name.startswith("notebooks/")), None)


def use_result(context: ApplicationContext, project: UUID, payload: dict[str, Any]) -> str:
    """The notebook of a saved result reads that result's files from now on."""
    found = projects.resolve(context.paths, str(project))
    notebook, read = notebook_of(payload), of_result(payload)
    if notebook is None or not _here(found, notebook):
        raise FinThesisError("The notebook of this result is no longer in the project.")
    store = Store(context.paths)
    for each in read:
        if each.omitted:
            raise FinThesisError(f"This result read too many files of {each.name} to list them.")
        dataset = store.load(each.name, each.kind)
        _, lost = reads.same(store.folder(each.kind, each.name), dataset, each.files)
        if lost:
            raise FinThesisError(f"{each.name}: {reads.explained(each.kind, lost)}")
    reads.saved(Path(found.directory), notebook, read, payload["run_id"], "same")
    return notebook
