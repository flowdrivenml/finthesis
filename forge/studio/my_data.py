"""The My data page: the datasets of the data registry on this computer.

It works from ``forge/datastore`` alone. The old registry is only asked, apart from
the list, whether it holds anything. Listing never reads a data file.
Only an opened dataset shows its first rows, and only those rows are read.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import sqlite3
from contextlib import ExitStack
from importlib import import_module
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore.store import Dataset, Store, StoreError
from forge.getdata import use
from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio.get_data import ProjectData
from forge.studio.my_rows import MyRows, Reader, rows

PAGE = 50
PREVIEW = 20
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
    notebook: str = Field(max_length=200)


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


def _preview(path: Path, kind: str) -> tuple[list[MyColumn], list[list[str]]]:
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
    name = path.name.lower()
    if not re.search(r"\.(csv|tsv|jsonl|ndjson|txt)(\.gz)?$", name):
        return [], []
    opener: Any = gzip.open if name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
        lines = [handle.readline(4000).rstrip("\r\n") for _ in range(PREVIEW + 1)]
    return [MyColumn(name="line", type="text")], [[line] for line in lines if line]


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
            columns, rows = _preview(first, dataset.kind)
        except (OSError, ValueError, ImportError, EOFError):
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
            )
            for v in dataset.versions
        ],
    )


def with_line(text: str, python: bool, name: str, variable: str) -> tuple[str, str, bool]:
    """The notebook with one more cell that loads the dataset."""
    call = f'data("{name}")'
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
    if not python:
        notebook = json.loads(text)
        notebook["cells"].append(
            {
                "id": uuid4().hex[:8],
                "cell_type": "code",
                "metadata": {},
                "source": f"{IMPORT}\n\n{line}",
                "execution_count": None,
                "outputs": [],
            }
        )
        return json.dumps(notebook, indent=1) + "\n", taken, True
    # marimo gives each name to one cell, so the import is written only once.
    if imported:
        cell = f"@app.cell\ndef _(data):\n    {line}\n    return ({taken},)\n"
    else:
        cell = f"@app.cell\ndef _():\n    {IMPORT}\n\n    {line}\n    return data, {taken}\n"
    guard = re.search(r'(?m)^if __name__ == "__main__":', text)
    if not guard:
        raise FinThesisError("This file does not look like a marimo notebook.")
    return f"{text[: guard.start()]}{cell}\n\n{text[guard.start() :]}", taken, True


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
    if dataset.kind != "canonical":
        raise FinThesisError("Notebooks read canonical data. This dataset is raw.")
    variable = re.sub(r"\W", "_", dataset.type.rsplit(".", 1)[-1])
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        descriptor = os.open(file, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=inside)
        with os.fdopen(descriptor, encoding="utf-8") as handle:
            text, mode = handle.read(), os.fstat(handle.fileno()).st_mode
        updated, variable, added = with_line(text, file.endswith(".py"), dataset.name, variable)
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


def router(context: ApplicationContext, data: ProjectData | None = None) -> APIRouter:
    api = APIRouter(prefix="/my-data")
    reader = Reader(lambda: Store(context.paths))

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
        return rows(context.paths, reader)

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

    @api.post("/delete-files")
    def delete_files(body: MyName) -> MyName:
        try:
            store = Store(context.paths)
            dataset = store.load(body.name, body.kind)
            item = MyItem(
                kind=dataset.kind,
                name=dataset.name,
                type=dataset.type,
                source=dataset.source,
                start=None,
                end=None,
                bytes=None,
                state="",
            )
            _describe(item, store, dataset, context.paths.data_root, {}, {})
            if not item.downloaded:
                raise FinThesisError("Only downloaded data can be deleted here.")
            busy = data.busy() if data else set[str]()
            if busy is None or body.name in busy:
                raise FinThesisError("A download is using it. Stop it first.")
            store.delete(body.name, body.kind, context.paths.data_root)
            return body
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/notebook")
    def notebook(body: MyAppend) -> MyAppended:
        try:
            with WorkspaceOwnership(context.paths):
                return append(context, body)
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    return api
