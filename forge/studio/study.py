"""Studio adapter for Study. Every read is local; nothing is downloaded from here."""

import json
import os
import shutil
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.datastore.store import Store
from forge.lab import projects
from forge.lab.editors import Editor
from forge.lab.papers.service import Papers
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio.session import shared_directory
from forge.study import notebooks, rules
from forge.study import page as study_page

_NOTES = "study-notes.json"
_writing = threading.Lock()
type Reading = Literal["", "read", "reading", "later"]


class StudyNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=2000)
    status: Reading = ""


class StudyNotes(BaseModel):
    entries: dict[str, StudyNote] = Field(default_factory=dict[str, StudyNote])


class StudyNoteChange(StudyNote):
    id: str = Field(pattern=r"^[a-z0-9-]{1,60}$")


class StudyNotebook(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["random", "spread", "volatility", "momentum", "study"]
    project: UUID
    editor: Editor = "marimo"


class StudyNotebookMade(BaseModel):
    notebook: str = ""
    # Set instead when the data is not there yet: where to get it, choices filled.
    get_data: str = ""


def _notes(context: ApplicationContext) -> StudyNotes:
    path = shared_directory(context) / _NOTES
    try:
        return StudyNotes.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return StudyNotes()
    except (OSError, ValidationError) as error:
        raise FinThesisError("Your study notes cannot be read. They were not changed.") from error


def _write_note(context: ApplicationContext, change: StudyNoteChange) -> None:
    with _writing:
        notes = _notes(context)
        if change.note or change.status:
            notes.entries[change.id] = StudyNote(note=change.note, status=change.status)
        else:
            notes.entries.pop(change.id, None)
        folder = shared_directory(context)
        with TemporaryDirectory(dir=folder) as temporary:
            written = Path(temporary) / _NOTES
            written.write_text(notes.model_dump_json(indent=2), encoding="utf-8")
            os.replace(written, folder / _NOTES)


def _has(store: Path, kind: str) -> bool:
    for manifest in (store / "raw").rglob("dataset.json"):
        try:
            if json.loads(manifest.read_bytes()).get("type") == kind:
                return True
        except (OSError, ValueError):
            continue
    return False


def get_data_link(data: str, today: datetime) -> str:
    """Get data with the choices filled in. Nothing is fetched until the person asks."""
    yesterday = (today - timedelta(days=1)).date()
    choice = {"i": "BTC|USDT|spot||", "to": yesterday.isoformat()}
    if data == "trades":
        choice |= {"kind": "trades", "from": yesterday.isoformat()}
    else:
        choice |= {
            "kind": "bars",
            "every": "1d",
            "from": (yesterday - timedelta(days=3 * 365)).isoformat(),
        }
    return "/get-data?" + urlencode(choice)


def _full_study(context: ApplicationContext, project: str) -> str:
    """The study notebook and its files, as the person's own copy."""
    folder = rules.latest()
    text = (folder / "study.ipynb").read_text(encoding="utf-8")
    files = sorted(folder.glob("*.csv"))
    path = notebooks.publish(context.paths, project, f"study-{folder.name}", ".ipynb", text)
    # A folder of data already there is the person's: it is used only if unchanged.
    for number in range(1, 100):
        data = path.parent / f"{path.stem}-data{'' if number == 1 else f'-{number}'}"
        if not data.exists() and not data.is_symlink():
            data.mkdir()
            for file in files:
                shutil.copyfile(file, data / file.name)
            break
    else:
        raise FinThesisError("There are too many copies of this study.")
    content = json.loads(path.read_text(encoding="utf-8"))
    for cell in content["cells"]:
        source = "".join(cell["source"])
        cell["source"] = source.replace('DATA = Path(".")', f"DATA = Path({data.name!r})")
    path.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path.name


def router(papers: Papers, context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/study")

    @api.get("")
    def overview() -> study_page.StudyPage:
        found = study_page.page()
        wanted = [paper for person in found.people for paper in person.papers]
        try:
            for paper, identity in zip(
                wanted, papers.locate([(p.doi, p.title) for p in wanted]), strict=True
            ):
                paper.local = identity
        except (FinThesisError, OSError):
            pass  # Papers that cannot be read leave each link at its official page.
        return found

    @api.get("/notes")
    def notes() -> StudyNotes:
        try:
            return _notes(context)
        except FinThesisError as exc:
            raise HTTPException(409, str(exc)) from exc

    @api.post("/notes")
    def note(body: StudyNoteChange) -> None:
        try:
            _write_note(context, body)
        except (FinThesisError, OSError) as exc:
            raise HTTPException(409, "Your note was not saved. " + str(exc)) from exc

    @api.post("/notebook")
    def notebook(body: StudyNotebook) -> StudyNotebookMade:
        try:
            project = str(body.project)
            store = Store(context.paths, testing=context.testing).root
            if body.kind != "study":
                data = notebooks.NOTEBOOKS[body.kind].data
                if data and not _has(store, data):
                    return StudyNotebookMade(get_data=get_data_link(data, datetime.now(UTC)))
            with WorkspaceOwnership(context.paths):
                projects.resolve(context.paths, project)
                if body.kind == "study":
                    return StudyNotebookMade(notebook="notebooks/" + _full_study(context, project))
                suffix = ".py" if body.editor == "marimo" else ".ipynb"
                made = notebooks.publish(
                    context.paths,
                    project,
                    notebooks.NOTEBOOKS[body.kind].name,
                    suffix,
                    notebooks.content(body.kind, body.editor, store),
                )
            return StudyNotebookMade(notebook="notebooks/" + made.name)
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(409, f"The notebook was not created. {exc}") from exc

    return api
