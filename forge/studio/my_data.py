"""The My data page: the datasets of the data registry on this computer.

It works from ``forge/datastore`` alone. The old registry is only asked, apart from
the list, whether it holds anything. Listing never reads a data file.
Only an opened dataset shows its first rows, and only those rows are read.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import json
import os
import re
import sqlite3
import tarfile
import zipfile
from contextlib import ExitStack
from importlib import import_module
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore import coverage
from forge.datastore.store import MANIFEST, Dataset, Store, StoreError
from forge.getdata import notebook, use
from forge.getdata.jobs import GetJob
from forge.getdata.targets import MORE_NAMES
from forge.instruments.values import array, obj
from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio.get_data import ProjectData, ignore_saved, publish_notebook, queue
from forge.studio.my_dataset import (
    MyAbout,
    MyFolder,
    MyOne,
    MyOwn,
    MySearch,
    MyStop,
    MyWanted,
    MyWork,
    One,
    reads_as,
    target_of,
)
from forge.studio.my_delete import Deleting, MyDelete, MyDeleteAsk, MyDeleted, MyDeletePlan
from forge.studio.my_reads import (
    MyChoice,
    MyRead,
    choose,
    readers,
)
from forge.studio.my_rows import MyRows, rows

PAGE = 50
PREVIEW = 20
LARGEST_ANSWER = 20 * 1024**2
OLD_STAGES = ("Merged", "Converted", "Normalized", "Raw")
OLD_WAIT_SECONDS = 3.0
IMPORT = "from forge.datastore import data"


class MyItem(BaseModel):
    kind: str
    name: str
    type: str
    source: str
    start: str | None
    end: str | None
    bytes: str | None
    state: str
    version: int | None = None
    # False only for data fetched for a project that nobody said to keep.
    keep: bool = True
    used_by: list[str] = []
    # Projects that used it and are no longer there.
    gone: list[str] = []
    # Fetched by Get data, so its files can be fetched again and may be deleted.
    downloaded: bool = False


class MyPage(BaseModel):
    items: list[MyItem]
    cursor: int | None
    sources: list[str]
    types: list[str]


class MyColumn(BaseModel):
    name: str
    type: str


class MyFile(BaseModel):
    path: str
    bytes: str
    rows: str | None
    start: str | None
    end: str | None


class MyVersion(BaseModel):
    version: int
    created_at: str
    adapter: str | None
    made_from: list[str]
    files: int
    state: str
    # The user deleted some of its files.
    deleted: bool = False


class MyDetail(BaseModel):
    item: MyItem
    format: str
    terms: str | None
    columns: list[MyColumn]
    rows: list[list[str]]
    files: list[MyFile]
    versions: list[MyVersion]


class MyName(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["raw", "canonical"]
    name: str = Field(max_length=200)


class MyAppend(MyName):
    project: UUID
    # Empty for a new notebook.
    notebook: str = Field(default="", max_length=200)
    editor: Literal["marimo", "jupyter"] = "marimo"


class MyNotebook(BaseModel):
    project: str
    project_name: str
    file: str
    # Writing into an open notebook could be undone by its own next save.
    open: bool


class MyAppended(BaseModel):
    notebook: str
    variable: str
    added: bool


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _wanted(item: MyItem, source: str, type: str, state: str, search: str) -> bool:
    return (
        (not source or source in item.source.split(", "))
        and (not type or type in item.type)
        and (not state or item.state == state)
        and (not search or search in item.name.lower())
    )


def _items(store: Store) -> list[MyItem]:
    return [
        MyItem(
            kind=e.kind,
            name=e.name,
            type=e.type,
            source=e.source,
            start=_text(e.start_time),
            end=_text(e.end_time),
            bytes=str(e.bytes),
            state=e.state,
            version=e.version,
        )
        for e in store.entries()
        # dataset.json is the truth; the database can be behind after a stop.
        if (store.folder(e.kind, e.name) / MANIFEST).is_file()
    ]


def _uses(context: ApplicationContext) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The projects there are, and which datasets each one lists."""
    found = projects.discover(context.paths).projects
    named: dict[str, list[str]] = {}
    for project in found:
        try:
            for name in use.listed(project):
                named.setdefault(name, []).append(project.id)
        except FinThesisError:
            continue
    return {project.id: project.name for project in found}, named


def _describe(
    item: MyItem,
    store: Store,
    dataset: Dataset,
    data_root: Path,
    there: dict[str, str],
    named: dict[str, list[str]],
) -> None:
    """Fill in who uses a dataset and what may be done with it."""
    noted = use.recorded(dataset.model_extra)
    ids = dict.fromkeys([p["id"] for p in noted] + named.get(item.name, []))
    item.keep = use.keeps(dataset.model_extra)
    item.used_by = [there[i] for i in ids if i in there]
    item.gone = [p["name"] for p in noted if p["id"] not in there]
    files = [file for version in dataset.versions for file in version.files]
    item.downloaded = all((file.model_extra or {}).get("url") for file in files) and use.inside(
        store, data_root, item.name, item.kind
    )


def page(
    context: ApplicationContext,
    *,
    source: str = "",
    type: str = "",
    state: str = "",
    search: str = "",
    offset: int = 0,
) -> MyPage:
    """The datasets, in pieces of about fifty."""
    store = Store(context.paths)
    every = _items(store)
    search = search.strip().lower()
    found = [item for item in every if _wanted(item, source, type, state, search)]
    items = found[offset : offset + PAGE]
    there, named = _uses(context)
    for item in items:
        # Sizes and times only: say at once when a file has gone or changed.
        try:
            dataset = store.load(item.name, item.kind)
            item.state = store.state(dataset, dataset.latest)
            _describe(item, store, dataset, context.paths.data_root, there, named)
        except (StoreError, OSError):
            item.state = "missing"
    return MyPage(
        items=items,
        cursor=offset + PAGE if offset + PAGE < len(found) else None,
        sources=sorted({item.source for item in every}),
        types=sorted({item.type for item in every}),
    )


async def older(context: ApplicationContext) -> bool:
    """Whether the old registry holds datasets. No, when it cannot say so quickly."""
    from forge.datasets import workspace_inventory

    async def any_row() -> bool:
        for stage in OLD_STAGES:
            rows, _ = await workspace_inventory.stage_page(context.paths, stage, 0)
            if rows:
                return True
        return False

    try:
        return await asyncio.wait_for(any_row(), OLD_WAIT_SECONDS)
    except (FinThesisError, sqlite3.Error, OSError, TimeoutError):
        return False


def _preview(path: Path, kind: str, names: list[str]) -> tuple[list[MyColumn], list[list[str]]]:
    """The columns and first rows of one file, reading no more than that."""
    if kind == "canonical":
        parquet: Any = import_module("pyarrow.parquet").ParquetFile(path)
        with parquet:
            columns = [MyColumn(name=f.name, type=str(f.type)) for f in parquet.schema_arrow]
            batch = next(parquet.iter_batches(batch_size=PREVIEW), None)
            if batch is None:
                return columns, []
            # Times stay numbers of nanoseconds, which Python dates cannot hold.
            pa: Any = import_module("pyarrow")
            values = [
                (c.cast(pa.int64()) if pa.types.is_timestamp(c.type) else c).to_pylist()
                for c in batch.columns
            ]
        return columns, [
            ["" if v is None else str(v) for v in row] for row in zip(*values, strict=True)
        ]
    return _original_rows(path, names)


def _original_rows(path: Path, names: list[str]) -> tuple[list[MyColumn], list[list[str]]]:
    """The first rows of an original file, also inside a zip or tar archive."""
    with ExitStack() as stack:
        name = path.name.lower()
        handle: Any = stack.enter_context(path.open("rb"))
        if name.endswith((".tar.gz", ".tgz")):
            archive = stack.enter_context(tarfile.open(fileobj=handle, mode="r|gz"))
            member = next((m for m in archive if m.isfile()), None)
            if member is None:
                return [], []
            handle, name = archive.extractfile(member), member.name.lower()
        elif name.endswith(".zip"):
            files = stack.enter_context(zipfile.ZipFile(handle))
            inner = files.infolist()[0]
            handle, name = stack.enter_context(files.open(inner)), inner.filename.lower()
        elif name.endswith(".gz"):
            handle, name = stack.enter_context(gzip.open(handle)), name.removesuffix(".gz")
        if name.endswith(".json") and path.stat().st_size < LARGEST_ANSWER:
            return _bars(handle.read())
        if not re.search(r"\.(csv|tsv|jsonl|ndjson|txt|data|log|json)$", name):
            return [], []
        # Never more than this many bytes of a line, however long it is.
        lines = [handle.readline(4000).decode("utf-8", "replace") for _ in range(PREVIEW + 1)]
    lines = [line.rstrip("\r\n") for line in lines if line.strip()]
    if not lines or not name.endswith((".csv", ".tsv")):
        return [MyColumn(name="line", type="text")], [[line] for line in lines[:PREVIEW]]
    rows = list(csv.reader(lines, delimiter="\t" if name.endswith(".tsv") else ","))
    if re.match(r"-?[0-9.]", rows[0][0]):
        # Without a heading row the names come from the source's documentation.
        wide = len(rows[0])
        heads = names if len(names) == wide else [f"column {n + 1}" for n in range(wide)]
    else:
        heads, rows = rows[0], rows[1:]
    whole = [(row + [""] * len(heads))[: len(heads)] for row in rows[:PREVIEW]]
    return [MyColumn(name=head, type="text") for head in heads], whole


def _bars(content: bytes) -> tuple[list[MyColumn], list[list[str]]]:
    """Alpaca's answers hold a list of bars for each symbol."""
    found = obj(obj(json.loads(content)).get("bars") or {}).values()
    bars = [obj(bar) for some in found for bar in array(some or [])[:PREVIEW]]
    heads = list(dict.fromkeys(str(key) for bar in bars for key in bar))
    rows = [[str(bar.get(head, "")) for head in heads] for bar in bars[:PREVIEW]]
    return [MyColumn(name=head, type="text") for head in heads], rows


def column_names(path: Path) -> tuple[str, ...]:
    """The columns of one canonical file, read from its schema alone."""
    schema: Any = import_module("pyarrow.parquet").read_schema(path)
    return tuple(str(name) for name in schema.names)


def detail(context: ApplicationContext, kind: str, name: str) -> MyDetail:
    store = Store(context.paths)
    dataset: Dataset = store.load(name, kind)
    latest = dataset.latest
    state = store.state(dataset, latest)
    starts = [f.start_time for f in latest.files if f.start_time is not None]
    ends = [f.end_time for f in latest.files if f.end_time is not None]
    columns: list[MyColumn] = []
    rows: list[list[str]] = []
    first = store.location(dataset, latest.files[0])
    if first.is_file():
        try:
            asked = target_of(dataset)
            names = notebook.columns(asked[0], asked[2]) if asked else []
            columns, rows = _preview(first, dataset.kind, names)
        except (OSError, ValueError, ImportError, EOFError, zipfile.BadZipFile, tarfile.TarError):
            pass  # The files and versions are still worth showing.
    return MyDetail(
        item=MyItem(
            kind=dataset.kind,
            name=dataset.name,
            type=dataset.type,
            source=dataset.source,
            start=_text(min(starts, default=None)),
            end=_text(max(ends, default=None)),
            bytes=str(sum(f.bytes for f in latest.files)),
            state=state,
            version=latest.version,
        ),
        format=dataset.format,
        terms=dataset.terms,
        columns=columns,
        rows=rows,
        files=[
            MyFile(
                path=str(store.location(dataset, f)),
                bytes=str(f.bytes),
                rows=_text(f.rows),
                start=_text(f.start_time),
                end=_text(f.end_time),
            )
            for f in latest.files[:200]
        ],
        versions=[
            MyVersion(
                version=v.version,
                created_at=v.created_at,
                adapter=v.adapter,
                made_from=[f"{m.get('name')} v{m.get('version')}" for m in v.made_from],
                files=len(v.files),
                state=store.state(dataset, v),
                deleted=store.deleted(dataset, v),
            )
            for v in dataset.versions
        ],
    )


class Loading(BaseModel):
    """A cell that loads one dataset."""

    code: str
    variable: str
    # Every name the cell gives the notebook.
    names: list[str]


def with_line(text: str, python: bool, name: str, variable: str) -> tuple[str, str, bool]:
    """The notebook with one more cell that loads the dataset."""
    return _with_data(text, python, f'data("{name}")', variable)


def _with_data(text: str, python: bool, call: str, variable: str) -> tuple[str, str, bool]:
    if call in text:
        return text, variable, False
    taken = variable
    number = 1
    while re.search(rf"(?m)(^|\s){taken}\s*=[^=]", text):
        number += 1
        taken = f"{variable}_{number}"
    imported = re.search(rf"(?m)^\s*{re.escape(IMPORT)}\s*$", text) is not None
    if not imported and re.search(r"(?m)^\s*data\s*=[^=]", text):
        raise FinThesisError("This notebook already uses the name `data` for something else.")
    line = f"{taken} = {call}"
    # marimo gives each name to one cell, so the import is written only once.
    if python and imported:
        return _with_cell(text, python, line, [taken], needs="data"), taken, True
    names = ["data", taken]
    return _with_cell(text, python, f"{IMPORT}\n\n{line}", names), taken, True


def _with_cell(text: str, python: bool, code: str, names: list[str], needs: str = "") -> str:
    """The notebook with one more cell at its end."""
    if not python:
        written = json.loads(text)
        written["cells"].append(
            {
                "id": uuid4().hex[:8],
                "cell_type": "code",
                "metadata": {},
                "source": code,
                "execution_count": None,
                "outputs": [],
            }
        )
        return json.dumps(written, indent=1) + "\n"
    body = "".join(f"    {line}\n" if line else "\n" for line in code.splitlines())
    given = ", ".join(names) if len(names) > 1 else f"({names[0]},)"
    guard = re.search(r'(?m)^if __name__ == "__main__":', text)
    if not guard:
        raise FinThesisError("This file does not look like a marimo notebook.")
    cell = f"@app.cell\ndef _({needs}):\n{body}    return {given}\n"
    return f"{text[: guard.start()]}{cell}\n\n{text[guard.start() :]}"


def _source(store: Store, dataset: Dataset) -> notebook.Source | None:
    """What Get data's own notebooks say about an original, when it came from there."""
    asked = reads_as(dataset)
    days = coverage.dates(coverage.coverage(dataset).days)
    if not asked or not days:
        return None
    folder = store.folder("raw", dataset.name)
    return notebook.Source(asked[0], folder, days[0][0], days[-1][1], asked[1])


def _call(dataset: Dataset) -> tuple[str, str]:
    """How ``data`` loads a dataset, and what to call it."""
    variable = re.sub(r"\W", "_", dataset.type.rsplit(".", 1)[-1])
    if dataset.kind == "canonical":
        return f'data("{dataset.name}")', variable
    # The paths of the files, exactly as they are.
    return f'data("{dataset.name}", kind="raw")', variable + "_files"


# How a reader that noted nothing listed a dataset's files.
_UNNOTED = 'sorted(latest["files"], key='
_LARGEST_NOTEBOOK = 20_000_000


def _follows(text: str, folder: str) -> bool:
    """Whether the notebook opens the folder with a reader that notes what it read.

    Notebooks made before that was noted get a new cell when the user asks for one.
    """
    text = text.replace('\\"', '"')
    cells = re.split(r'(?m)^@app\.cell|"cell_type"', text)
    noting = [cell for cell in cells if "forge.datastore.reads" in cell]
    # Get data's own notebooks have the reader in a cell that the others share.
    shared = any("def read_" not in cell for cell in noting)
    # Massive's and Kalshi's first readers noted nothing, beside a shared cell that does.
    stale = _UNNOTED in text
    return any(
        folder in cell
        and (
            (cell in noting and _UNNOTED not in cell)
            or (shared and not (stale and re.search(r"\b(massive_rows|kalshi_\w+)\(", cell)))
        )
        for cell in cells
    )


def behind(context: ApplicationContext, wanted: list[tuple[str, str]]) -> list[MyRead]:
    """Notebooks from Get data that open these files without noting which ones."""
    store = Store(context.paths)
    folders: dict[str, str] = {}
    for kind, name in wanted:
        if kind != "raw":
            continue
        try:
            if source := _source(store, store.load(name, "raw")):
                folders[repr(str(source.folder))] = name
        except StoreError:
            continue
    found: list[MyRead] = []
    if not folders:
        return found
    for project in projects.discover(context.paths, limit=512).projects:
        for file in editors.notebooks(project):
            path = project.directory / "notebooks" / file
            try:
                if path.stat().st_size > _LARGEST_NOTEBOOK:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            plain = text.replace('\\"', '"')
            for folder, name in folders.items():
                if folder not in plain or _follows(text, folder):
                    continue
                found.append(
                    MyRead(
                        id="",
                        project=project.id,
                        project_name=project.name,
                        notebook="notebooks/" + file,
                        format="original",
                        files=0,
                        result=None,
                        use="new",
                        different="",
                        lost="",
                        needs_cell=True,
                        dataset=name,
                    )
                )
    return found


def with_dataset(store: Store, text: str, python: bool, dataset: Dataset) -> tuple[str, str, bool]:
    if dataset.kind == "raw" and (source := _source(store, dataset)):
        if _follows(text, repr(str(source.folder))):
            return text, "", False
        code, variable, function = notebook.loader(source, text)
        return _with_cell(text, python, code, [variable, function]), variable, True
    call, variable = _call(dataset)
    return _with_data(text, python, call, variable)


def new_notebook(context: ApplicationContext, body: MyAppend) -> MyAppended:
    """A notebook of its own, written the way Get data writes them."""
    paths = context.paths
    store = Store(paths)
    project = projects.resolve(paths, str(body.project))
    dataset = store.load(body.name, body.kind)
    source = _source(store, dataset) if dataset.kind == "raw" else None
    call, variable = _call(dataset)
    if source:
        content, variable = notebook.content(body.editor, [source]), ""
    else:
        code = f"{IMPORT}\n\n{variable} = {call}\n{variable}"
        content = notebook.single(body.editor, code, f"data, {variable}")
    if dataset.source == "alpaca" or dataset.source in MORE_NAMES:
        ignore_saved(paths, project)
    base = re.sub(r"[^a-z0-9]+", "-", dataset.name.lower()).strip("-")
    suffix = ".py" if body.editor == "marimo" else ".ipynb"
    file = publish_notebook(paths, project, base, suffix, content)
    use.record(store, project, dataset.name, dataset.kind)
    return MyAppended(notebook="notebooks/" + file, variable=variable, added=True)


def is_open(context: ApplicationContext, project: str, file: str) -> bool:
    """Whether an editor of this Studio has the notebook open."""
    from forge.studio import lab

    return any(
        server.status.project_id == project
        and server.status.state != "stopped"
        and (server.notebook or "").removeprefix("notebooks/") == file
        for server in lab.owned(context)
    )


def notebooks(context: ApplicationContext) -> list[MyNotebook]:
    """Every notebook, read from the project folders alone."""
    return [
        MyNotebook(
            project=project.id,
            project_name=project.name,
            file=file,
            open=is_open(context, project.id, file),
        )
        for project in projects.discover(context.paths, limit=512).projects
        for file in editors.notebooks(project)
    ]


def append(context: ApplicationContext, body: MyAppend) -> MyAppended:
    paths = context.paths
    project = projects.resolve(paths, str(body.project))
    # Notebooks are listed to the pages with their folder, and stored without it.
    file = body.notebook.removeprefix("notebooks/")
    if file not in editors.notebooks(project):
        raise FinThesisError("Choose a notebook of that project.")
    if is_open(context, project.id, file):
        # Its own next save could undo what is written here.
        raise FinThesisError("Close that notebook first.")
    dataset = Store(paths).load(body.name, body.kind)
    if dataset.source == "alpaca" or dataset.source in MORE_NAMES:
        # Takes the workspace for itself, so it comes before this does.
        ignore_saved(paths, project)
    with WorkspaceOwnership(paths), ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        descriptor = os.open(file, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=inside)
        with os.fdopen(descriptor, encoding="utf-8") as handle:
            text, mode = handle.read(), os.fstat(handle.fileno()).st_mode
        updated, variable, added = with_dataset(Store(paths), text, file.endswith(".py"), dataset)
        # A second project using it is noted too.
        use.record(Store(paths), project, dataset.name, dataset.kind)
        if added:
            temporary = f".{file}.{uuid4().hex}.tmp"
            out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=inside)
            with os.fdopen(out, "w", encoding="utf-8") as handle:
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, file, src_dir_fd=inside, dst_dir_fd=inside)
    return MyAppended(notebook=body.notebook, variable=variable, added=added)


def router(
    context: ApplicationContext, data: ProjectData | None = None, one: One | None = None
) -> APIRouter:
    api = APIRouter(prefix="/my-data")
    data = data or ProjectData(context, queue(context), lambda: False)
    chosen = one or One(context, data)
    deleting = Deleting(chosen)

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(409, str(error))

    @api.get("")
    def listing(
        source: str = "",
        type: str = "",
        state: str = "",
        search: str = "",
        cursor: int = 0,
    ) -> MyPage:
        try:
            return page(
                context,
                source=source,
                type=type,
                state=state,
                search=search[:128],
                offset=max(0, cursor),
            )
        except (FinThesisError, sqlite3.Error) as error:
            raise refuse(error) from None

    @api.get("/rows")
    def every_row() -> MyRows:
        return rows(context.paths, chosen.reader)

    @api.get("/older")
    async def has_older() -> bool:
        return await older(context)

    @api.get("/notebooks")
    def every_notebook() -> list[MyNotebook]:
        return notebooks(context)

    @api.get("/dataset")
    def opened(kind: Literal["raw", "canonical"], name: str) -> MyDetail:
        try:
            return detail(context, kind, name)
        except FinThesisError as error:
            raise refuse(error) from None

    @api.post("/check")
    def check(body: MyName) -> MyDetail:
        try:
            store = Store(context.paths)
            store.load(body.name, body.kind)
            store.check(body.name, full=True)
            return detail(context, body.kind, body.name)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/remove")
    def remove(body: MyName) -> MyName:
        try:
            Store(context.paths).remove(body.name, body.kind)
            return body
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/keep")
    def keep(body: MyName) -> MyName:
        try:
            Store(context.paths).mark(body.name, body.kind, keep=True)
            return body
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/delete/plan")
    def plan_delete(body: MyDeleteAsk) -> MyDeletePlan:
        try:
            return deleting.plan(body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/delete")
    def delete(body: MyDelete) -> list[MyDeleted]:
        try:
            return deleting.delete(body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/leftovers")
    def clear_leftovers() -> int:
        """The bytes freed from what a stopped deletion left."""
        try:
            return Store(context.paths).clear_leftovers().bytes
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/notebook")
    def use_in_notebook(body: MyAppend) -> MyAppended:
        try:
            if not body.notebook:
                return new_notebook(context, body)
            return append(context, body)
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    @api.get("/about")
    def about(id: str) -> MyAbout:
        try:
            return chosen.about(id)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/get")
    def get_days(body: MyWanted) -> GetJob:
        try:
            return chosen.get(body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/readers")
    def who_reads(id: str) -> list[MyRead]:
        try:
            both = chosen.pair(id).both
            wanted = [(held.dataset.kind, held.dataset.name) for held in both]
            return readers(context, wanted) + behind(context, wanted)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/readers")
    def choose_files(body: MyChoice) -> MyChoice:
        try:
            choose(context, body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None
        return body

    @api.post("/work/{action}")
    def begin(action: Literal["look", "convert", "check"], body: MyOne) -> MyWork:
        try:
            return {"look": chosen.look, "convert": chosen.convert, "check": chosen.check}[action](
                body.id
            )
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/work")
    def works(id: str) -> list[MyWork]:
        return chosen.works.of(id)

    @api.post("/stop")
    def stop(body: MyStop) -> list[MyWork]:
        chosen.works.stop(body.id, body.action)
        return chosen.works.of(body.id)

    @api.post("/find")
    def find_files(body: MySearch) -> MyWork:
        try:
            return chosen.search(body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/find/save")
    def save_places(body: MyOne) -> int:
        try:
            return chosen.save(body.id)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/folder")
    def folder(path: str = "") -> MyFolder:
        try:
            return chosen.folder(path[:4000])
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/folder/open")
    def open_folder(body: MyOne) -> MyOne:
        try:
            chosen.open_folder(body.id)
            return body
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/own")
    def add_own(body: MyOwn) -> MyWork:
        try:
            return chosen.add_own(body)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    return api
