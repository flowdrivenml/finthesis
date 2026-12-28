"""Import a project from a link, folder, ZIP or notebook, and read it safely."""

import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore.store import Store
from forge.historical.archives.storage.files import disk
from forge.lab import projects
from forge.lab.environments import management
from forge.lab.projects import fetch, imported, own_data, runnable
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext
from forge.studio import links, my_data
from forge.studio.get_data import OnlyDataset, ProjectData

UPLOAD_LIMIT = fetch.MAX_BYTES
_RUNNING = 4


class Begin(imported.ImportSource):
    model_config = ConfigDict(extra="forbid")


class ImportJob(BaseModel):
    id: str
    status: Literal["running", "complete", "failed", "cancelled"]
    step: str
    message: str = ""
    project: str = ""
    seconds: float = 0


class ImportStarted(BaseModel):
    """A running job, or the project that already holds this."""

    job: ImportJob | None = None
    existing: str = ""
    name: str = ""


class ImportDownload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=4096)


class ImportInstall(runnable.ImportChoices):
    model_config = ConfigDict(extra="forbid")
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class ImportDeletion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=256)
    environment: bool = False
    # The datasets the person ticked; only those still safe to delete are deleted.
    data: list[str] = Field(default_factory=list[str], max_length=1000)


class ImportChange(BaseModel):
    status: str
    path: str


class ImportUpdates(BaseModel):
    available: bool
    commit: str
    files: list[ImportChange]
    local: list[str]


class ImportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commit: str = Field(pattern="^[a-f0-9]{40}$")


class ImportData(BaseModel):
    reads: own_data.Reads
    # Suggestions from My data for each file, by its path in the code.
    suggestions: dict[str, list[own_data.Suggestion]]


class ImportAddData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=200)


class Jobs:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.items: dict[str, tuple[ImportJob, threading.Event]] = {}

    def start(self, work: Callable[[fetch.Progress, threading.Event], str]) -> ImportJob:
        job = ImportJob(id=uuid4().hex, status="running", step="Starting")
        cancel = threading.Event()
        with self.lock:
            if sum(j.status == "running" for j, _ in self.items.values()) >= _RUNNING:
                raise HTTPException(409, "Wait for the other imports to finish.")
            for key in [k for k, (j, _) in self.items.items() if j.status != "running"][:-20]:
                del self.items[key]
            self.items[job.id] = job, cancel

        def run() -> None:
            began = time.monotonic()
            # uv is stopped too when the reader cancels.
            management.cancellation.set(cancel)

            def progress(step: str) -> None:
                job.step = step

            try:
                job.project = work(progress, cancel)
                job.status = "complete"
            except FinThesisError as exc:
                job.status = "cancelled" if cancel.is_set() else "failed"
                job.message = str(exc)
            except Exception:
                job.status = "failed"
                job.message = "The import stopped unexpectedly. Try again."
            job.seconds = round(time.monotonic() - began, 1)

        threading.Thread(target=run, daemon=True).start()
        return job

    def running(self) -> bool:
        with self.lock:
            return any(job.status == "running" for job, _ in self.items.values())

    def get(self, identity: str) -> tuple[ImportJob, threading.Event]:
        with self.lock:
            if item := self.items.get(identity):
                return item
        raise HTTPException(404, "That import is no longer known. Try again.")


def _notebook(item: projects.Project, path: str) -> tuple[Path, bool]:
    """A notebook of the project, and whether it is a marimo file."""
    view = imported.view(item, path)
    if not view.notebook:
        raise FinThesisError("That file is not a notebook.")
    return imported.files_root(item).resolve() / path, view.notebook.editor == "marimo"


def _candidates(paths: ProjectPaths) -> list[own_data.Candidate]:
    """Your canonical datasets, with their markets, times and column names."""
    store = Store(paths)
    found: list[own_data.Candidate] = []
    for entry in store.entries()[:500]:
        if entry.kind != "canonical":
            continue
        try:
            dataset = store.load(entry.name, entry.kind)
            first = store.location(dataset, dataset.latest.files[0])
            columns = my_data.column_names(first) if first.is_file() else ()
        except (FinThesisError, OSError, ValueError, IndexError):
            continue
        found.append(
            own_data.Candidate(
                name=entry.name,
                type=entry.type,
                symbols=tuple(
                    (m.symbol, m.base or "", m.quote or "") for m in dataset.markets[:50]
                ),
                start_ns=entry.start_time,
                end_ns=entry.end_time,
                columns=columns,
            )
        )
    return found


def router(
    context: ApplicationContext, jobs: Jobs | None = None, only: ProjectData | None = None
) -> APIRouter:
    api = APIRouter()
    paths = context.paths
    jobs = jobs or Jobs()

    def project(identity: UUID) -> projects.Project:
        return projects.resolve(paths, str(identity))

    @api.post("/imports")
    def begin(body: Begin) -> ImportStarted:
        imported.clean(paths)
        if not body.again and (found := imported.existing(paths, body)):
            return ImportStarted(existing=found.id, name=found.name)
        return ImportStarted(
            job=jobs.start(
                lambda progress, cancel: imported.create(paths, body, progress, cancel).id
            )
        )

    @api.post("/imports/upload")
    async def upload(request: Request, upload: str, name: str) -> None:
        """One dropped file, streamed to disk. A folder arrives file by file."""
        destination = await disk(imported.upload_path, paths, upload, name)
        total = 0
        try:
            await disk(destination.parent.mkdir, parents=True, exist_ok=True)
            with destination.open("xb") as out:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > UPLOAD_LIMIT:
                        raise HTTPException(413, "The file is larger than 2 GiB.")
                    await disk(out.write, chunk)
        except BaseException:
            shutil.rmtree(destination.parent, ignore_errors=True)
            raise

    @api.get("/imports/{identity}")
    def status(identity: str) -> ImportJob:
        return jobs.get(identity)[0]

    @api.post("/imports/{identity}/cancel")
    def cancel(identity: str) -> None:
        jobs.get(identity)[1].set()

    @api.get("/projects/{project_id}/import")
    def overview(project_id: UUID) -> imported.ImportOverview:
        return imported.overview(project(project_id))

    @api.get("/projects/{project_id}/import/file")
    def file(project_id: UUID, path: str) -> imported.ImportFile:
        return imported.view(project(project_id), path)

    @api.post("/projects/{project_id}/import/download")
    def large(project_id: UUID, body: ImportDownload) -> ImportJob:
        item = project(project_id)

        def work(progress: fetch.Progress, cancel: threading.Event) -> str:
            imported.download(item, body.path, progress, cancel)
            return item.id

        return jobs.start(work)

    @api.post("/projects/{project_id}/import/history")
    def history(project_id: UUID) -> ImportJob:
        item = project(project_id)

        def work(progress: fetch.Progress, cancel: threading.Event) -> str:
            imported.history(item, progress, cancel)
            return item.id

        return jobs.start(work)

    @api.post("/projects/{project_id}/import/review")
    def review(project_id: UUID, body: runnable.ImportChoices) -> runnable.ImportReview:
        return runnable.review(paths, project(project_id), body)

    @api.post("/projects/{project_id}/import/install")
    def install(project_id: UUID, body: ImportInstall) -> ImportJob:
        item = project(project_id)

        def work(progress: fetch.Progress, _: threading.Event) -> str:
            runnable.install(paths, item, body, body.digest, progress)
            return item.id

        return jobs.start(work)

    @api.post("/projects/{project_id}/import/trust")
    def trust(project_id: UUID) -> None:
        runnable.trust(project(project_id))

    @api.post("/projects/{project_id}/import/delete")
    def delete(project_id: UUID, body: ImportDeletion) -> str:
        item = project(project_id)
        # Checked now, while the project's own list is still there.
        chosen = [o for o in only.offered(item) if o.name in body.data] if only else []
        said = runnable.delete(paths, item, body.confirm, body.environment)
        return f"{said} {only.delete(chosen)}" if only and chosen else said

    @api.get("/projects/{project_id}/import/only-data")
    def only_data(project_id: UUID) -> list[OnlyDataset]:
        found = only.offered(project(project_id)) if only else []
        return [OnlyDataset(name=item.name, bytes=str(item.bytes)) for item in found]

    @api.post("/projects/{project_id}/import/updates")
    def updates(project_id: UUID) -> ImportUpdates:
        item = project(project_id)
        found = imported.check_updates(item, threading.Event())
        record = imported.record(item)
        return ImportUpdates(
            available=bool(record and found.commit != record.commit),
            commit=found.commit,
            files=[ImportChange(status=f.status, path=f.path) for f in found.files],
            local=list(found.local),
        )

    @api.post("/projects/{project_id}/import/update")
    def update(project_id: UUID, body: ImportUpdate) -> ImportJob:
        item = project(project_id)

        def work(progress: fetch.Progress, cancel: threading.Event) -> str:
            imported.update(item, body.commit, progress, cancel)
            return item.id

        return jobs.start(work)

    @api.get("/projects/{project_id}/import/data")
    def data(project_id: UUID, path: str) -> ImportData:
        item = project(project_id)
        notebook, _ = _notebook(item, path)
        view = imported.view(item, path)
        assert view.notebook
        files, columns, downloads = own_data.reads(view.notebook.cells)
        root = imported.files_root(item).resolve()

        def present(name: str) -> bool:
            return any(
                target.is_relative_to(root) and target.is_file()
                for target in ((notebook.parent / name).resolve(), (root / name).resolve())
            )

        found = [own_data.DataFile(path=f, found=present(f)) for f in files]
        candidates = _candidates(paths) if any(not f.found for f in found) else []
        return ImportData(
            reads=own_data.Reads(files=found, columns=columns, downloads=downloads),
            suggestions={
                f.path: own_data.suggest(f.path, columns, candidates) for f in found if not f.found
            },
        )

    @api.post("/projects/{project_id}/import/data")
    def add_data(project_id: UUID, body: ImportAddData) -> str:
        """A copy of the notebook with one more cell that loads your dataset."""
        item = project(project_id)
        notebook, marimo = _notebook(item, body.path)
        if notebook.suffix == ".py" and not marimo:
            raise FinThesisError("Data can be added to a notebook, not to a script.")
        dataset = Store(paths).load(body.name, "canonical")
        text, _, _ = my_data.with_line(
            notebook.read_text(encoding="utf-8"),
            notebook.suffix == ".py",
            dataset.name,
            "my_data",
        )
        return imported.add_copy(item, body.path, text)

    @api.post("/imports/waiting")
    def waiting() -> str:
        """A link handed over by `ft studio link`, given out once."""
        return links.take(context)

    return api
