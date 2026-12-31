"""Downloads that wait in a queue, one at a time, and outlive the page.

The queue is written to disk, so after a restart an unfinished download can
continue; files that are complete are not fetched again. Nothing starts by
itself.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from forge.datastore import coverage
from forge.datastore.store import Store
from forge.instruments.alpaca import Key
from forge.shared.errors import FinThesisError

from . import alpaca, engine, more
from .more.base import Context
from .more.keys import Keys
from .standard import Standard
from .targets import ALL_NAMES, DataTarget, SourceTarget

type GetState = Literal["queued", "running", "done", "failed", "stopped", "confirm"]
type GetKind = Literal[
    "bars",
    "mark-index",
    "trades",
    "option-trades",
    "quotes",
    "order-book",
    "funding",
    "open-interest",
    "liquidations",
]
_KEPT = 30


class GetPart(BaseModel):
    """One instrument's one kind of data."""

    target: DataTarget | SourceTarget
    kind: GetKind
    # The set of files, such as ``bars-1h``; the kind itself when left empty.
    data: str = ""
    state: GetState = "queued"
    message: str = ""
    dataset: str = ""
    # The days that are there afterwards.
    days: int = 0
    # Every wanted day is here, so the source is not asked.
    here: bool = False
    # The Standard format was made too, or was here.
    standard: bool = False


class GetJob(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    source: str
    parts: list[GetPart]
    first: date
    last: date
    # Only these days, both ends included, when they are not all of them.
    only: list[tuple[date, date]] | None = None
    one_day: bool = False
    # Ask a source again for days that are here or were empty.
    refresh: bool = False
    # The name of a login already set up on this computer; never a key.
    login: str = ""
    confirmed: bool = False
    # Say the size first, also when it is small.
    ask: bool = False
    then: Literal["notebook", "download"] = "download"
    project: str | None = None
    editor: Literal["marimo", "jupyter"] = "marimo"
    state: GetState = "queued"
    message: str = ""
    files: int = 0
    done: int = 0
    bytes: int = 0
    # Set when the download asks first.
    size: int = 0
    free: int = 0
    notebook: str = ""

    # One notebook with the prices of every instrument beside each other.
    compare: bool = False
    # The question that the notebook asks, from ``questions.toml``.
    question: str = ""
    # Make the Standard format too, for what can be converted.
    standard: bool = False
    # About how much room that needs, when the download asks first.
    standard_size: int = 0

    @property
    def sources(self) -> list[str]:
        """An order can hold instruments of several sources; ``source`` is the first."""
        return list(dict.fromkeys([self.source, *(part.target.source for part in self.parts)]))

    @property
    def label(self) -> str:
        symbols = ", ".join(dict.fromkeys(part.target.symbol for part in self.parts))
        return f"{', '.join(ALL_NAMES[source] for source in self.sources)} {symbols}"


def _newest(data: Store, name: str, until: date) -> date:
    """For one day: the day that was fetched."""
    runs = coverage.coverage(data.load(name, "raw")).days
    days = [min(last, until.toordinal()) for first, last in runs if first <= until.toordinal()]
    return date.fromordinal(max(days)) if days else until


# Makes the notebook of a finished job and returns its name.
type MakeNotebook = Callable[[GetJob], str]


class Queue:
    def __init__(
        self,
        data_root: Path,
        store: Callable[[], Store],
        *,
        folder: str = "downloads",
        notebook: MakeNotebook | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        used: Callable[[GetJob, GetPart], None] | None = None,
        alpaca_key: Callable[[], Key | None] = lambda: None,
        keys: Keys | None = None,
        standard: Standard | None = None,
        **options: object,
    ) -> None:
        self.data_root = data_root
        self.store = store
        self.file = data_root / folder / "queue.json"
        self.folder = folder
        self.notebook = notebook
        self.transport = transport
        self.options = options
        # Told after each part, whatever came of it.
        self.used = used
        # Told which datasets a finished job brought something to.
        self.arrived: Callable[[list[str]], None] | None = None
        # Read when a download starts, so a removed key stops working at once.
        self.alpaca_key = alpaca_key
        self.keys = keys or Keys()
        self.standard = standard
        self._jobs: list[GetJob] | None = None
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop: set[str] = set()
        self._closing = False

    # Reading and writing

    def _load(self) -> list[GetJob]:
        if self._jobs is None:
            self._jobs = []
            try:
                saved = json.loads(self.file.read_text())
                self._jobs = [GetJob.model_validate(item) for item in saved]
            except FileNotFoundError:
                pass
            except (OSError, ValueError, ValidationError):
                # An unreadable queue only loses its list; the files stay.
                self._jobs = []
            for job in self._jobs:
                if job.state in ("queued", "running"):
                    job.state = "stopped"
                    job.message = "Studio was closed. Press Continue."
        return self._jobs

    def _save(self) -> None:
        jobs = self._load()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps([job.model_dump(mode="json") for job in jobs]))
        os.replace(temporary, self.file)

    def jobs(self) -> list[GetJob]:
        with self._lock:
            return [job.model_copy(deep=True) for job in self._load()]

    def busy(self) -> bool:
        with self._lock:
            return any(job.state in ("queued", "running") for job in self._jobs or [])

    def _find(self, job_id: str) -> GetJob:
        for job in self._load():
            if job.id == job_id:
                return job
        raise FinThesisError("There is no such download.")

    # What the person asks

    def add(self, job: GetJob) -> GetJob:
        with self._lock:
            jobs = self._load()
            jobs.append(job)
            finished = [j for j in jobs if j.state == "done"]
            for old in finished[: max(0, len(jobs) - _KEPT)]:
                jobs.remove(old)
            self._save()
            self._wake()
            return job.model_copy(deep=True)

    def resume(self, job_id: str, *, confirmed: bool = False) -> GetJob:
        with self._lock:
            job = self._find(job_id)
            if job.state in ("queued", "running"):
                return job.model_copy(deep=True)
            if more.costs(job.source):
                # One yes is for one run: going on again costs money again.
                job.refresh = False
                if not confirmed:
                    job.state = "confirm"
                    job.message = (
                        "Going on asks Amazon again, and Amazon charges you for it. Only "
                        "files that are not here yet are downloaded."
                    )
                    self._save()
                    return job.model_copy(deep=True)
            job.state, job.message = "queued", ""
            job.confirmed = job.confirmed or confirmed
            self._stop.discard(job.id)
            self._save()
            self._wake()
            return job.model_copy(deep=True)

    def stop(self, job_id: str) -> GetJob:
        with self._lock:
            job = self._find(job_id)
            self._stop.add(job.id)
            if job.state in ("queued", "confirm"):
                job.state = "stopped"
                self._save()
            return job.model_copy(deep=True)

    def dismiss(self, job_id: str) -> None:
        """Takes a finished line off the page. No file is touched."""
        with self._lock:
            job = self._find(job_id)
            if job.state in ("queued", "running"):
                raise FinThesisError("Stop the download first.")
            self._load().remove(job)
            self._save()

    # The worker

    def _wake(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()

    def _work(self) -> None:
        while True:
            with self._lock:
                job = next((j for j in self._load() if j.state == "queued"), None)
                if job is None or self._closing:
                    self._thread = None
                    return
                job.state = "running"
                job.files = job.done = job.bytes = 0
                self._save()
            try:
                self._run(job)
            except Exception as error:  # Whatever happens, the page must hear of it.
                job.state, job.message = "failed", f"The download failed ({type(error).__name__})."
            with self._lock:
                if more.costs(job.source):
                    job.confirmed = False
                self._save()

    def _run(self, job: GetJob) -> None:
        stopped = lambda: job.id in self._stop or self._closing  # noqa: E731
        before_files = before_done = before_bytes = 0
        for part in job.parts:
            if part.state == "done":
                continue
            progress = engine.Progress()
            part.state = "running"

            def show(
                part: GetPart = part,
                progress: engine.Progress = progress,
                before: tuple[int, int, int] = (before_files, before_done, before_bytes),
            ) -> bool:
                job.files = before[0] + progress.files
                job.done = before[1] + progress.done
                job.bytes = before[2] + progress.bytes
                job.message = progress.message
                part.dataset = progress.dataset
                return stopped()

            try:
                if part.here:
                    progress.dataset = part.dataset
                else:
                    asyncio.run(self._fetch(job, part, progress, show))
                if job.standard:
                    self._convert(job, part, progress, show)
                part.state, part.message = "done", progress.message
            except engine.Stopped:
                show()
                self._used(job, part)
                part.state = "queued"
                job.state = "stopped"
                job.message = "Stopped. Complete files are kept."
                return
            except engine.TooBig as ask:
                part.state = "queued"
                job.state, job.size, job.free = "confirm", ask.size, ask.free
                job.standard_size = round(ask.size * self._also(job, part))
                job.message = ""
                return
            except FinThesisError as error:
                part.state, part.message = "failed", str(error)
            except (httpx.HTTPError, OSError) as error:
                part.state, part.message = "failed", engine.why(error)
            show()
            self._used(job, part)
            part.days = progress.days
            before_files, before_done, before_bytes = job.files, job.done, job.bytes
        failed = [part for part in job.parts if part.state == "failed"]
        done = [part.dataset for part in job.parts if part.state == "done" and part.dataset]
        if self.arrived and done:
            self.arrived(list(dict.fromkeys(done)))
        job.state = "failed" if failed else "done"
        job.message = " ".join(
            dict.fromkeys(f"{part.target.symbol}: {part.message}" for part in job.parts)
            if len(job.parts) > 1
            else [job.parts[0].message]
        )
        if job.then == "notebook" and self.notebook and len(failed) < len(job.parts):
            try:
                job.notebook = self.notebook(job)
            except FinThesisError as error:
                job.message += f" The notebook could not be made: {error}"

    def _also(self, job: GetJob, part: GetPart) -> float:
        """How large the Standard format is beside this original; 0 when none is made."""
        if not job.standard or not self.standard or not isinstance(part.target, DataTarget):
            return 0
        target = part.target
        offer = self.standard.offers(target.source, target.category, part.data or part.kind)
        return offer.size if offer else 0

    def _convert(
        self, job: GetJob, part: GetPart, progress: engine.Progress, show: Callable[[], bool]
    ) -> None:
        """Make the Standard format of the wanted days, also of those that were here."""
        if not self.standard or not self._also(job, part):
            return
        said = progress.message

        def shown(done: int, total: int) -> None:
            progress.message = f"Making the Standard format, {done} of {total} files"

        name = progress.dataset
        days = job.only or [(job.first, job.last)]
        if job.one_day:
            newest = _newest(self.store(), name, job.last)
            days = [(newest, newest)]
        runs = [coverage.run(first, last) for first, last in days]
        try:
            made = self.standard.convert(name, show, shown, runs)
        except FinThesisError as error:
            why = f"The original is here, but not the Standard format. {error}"
            raise FinThesisError(why) from None
        part.standard = True
        progress.message = " ".join(
            [said, "The Standard format is here too."]
            + ([f"{made.noted} files have notes: see My data."] if made.noted > 1 else [])
            + (["One file has notes: see My data."] if made.noted == 1 else [])
        ).strip()

    async def _fetch(
        self, job: GetJob, part: GetPart, progress: engine.Progress, stopped: Callable[[], bool]
    ) -> None:
        if isinstance(part.target, SourceTarget):
            await more.SOURCES[part.target.source].run(
                self.context(job, progress, stopped),
                part.target,
                part.data or part.kind,
                job.first,
                job.last,
            )
            return
        if part.target.source == "alpaca":
            settings = self.options.get("settings")
            await alpaca.run(
                part.target,
                part.data or part.kind,
                job.first,
                job.last,
                self.store(),
                self.data_root,
                progress,
                key=self.alpaca_key(),
                settings=settings,  # pyright: ignore[reportArgumentType]
                transport=self.transport,
                stopped=stopped,
                folder=self.folder,
                keep=job.then == "download",
                only=job.only,
                one_day=job.one_day,
            )
            return
        await engine.run(
            part.target,
            part.data or part.kind,
            job.first,
            job.last,
            self.store(),
            self.data_root,
            progress,
            one_day=job.one_day,
            confirmed=job.confirmed,
            transport=self.transport,
            stopped=stopped,
            folder=self.folder,
            keep=job.then == "download",
            only=job.only,
            also=self._also(job, part),
            ask=job.ask,
            **self.options,  # pyright: ignore[reportArgumentType]
        )

    def context(
        self,
        job: GetJob | None = None,
        progress: engine.Progress | None = None,
        stopped: Callable[[], bool] = lambda: False,
        *,
        source: str = "",
    ) -> Context:
        """What a source with its own page works with."""
        source = job.source if job else source
        context = Context(
            self.store(),
            self.data_root,
            self.folder,
            progress or engine.Progress(),
            transport=self.transport,
            stopped=stopped,
            today=self.options.get("today"),  # pyright: ignore[reportArgumentType]
            key=self.keys.get(source) if more.SOURCES[source].INFO.takes_key else None,
        )
        if settings := self.options.get("settings"):
            context.settings = settings  # pyright: ignore[reportAttributeAccessIssue]
        if job:
            context.confirmed, context.refresh = job.confirmed, job.refresh
            context.keep, context.login = job.then == "download", job.login
        return context

    @contextmanager
    def idle(self, source: str) -> Generator[None]:
        """Hold the queue still; refuse while this source is being downloaded."""
        with self._lock:
            if any(source in j.sources and j.state in ("queued", "running") for j in self._load()):
                raise FinThesisError("Wait for the download to finish, or stop it first.")
            yield

    def stop_source(self, source: str) -> None:
        with self._lock:
            waiting = [
                job.id
                for job in self._load()
                if source in job.sources and job.state in ("queued", "running", "confirm")
            ]
        for job_id in waiting:
            self.stop(job_id)

    def _used(self, job: GetJob, part: GetPart) -> None:
        if not self.used or not part.dataset:
            return
        try:
            self.used(job, part)
        except (FinThesisError, OSError) as error:
            part.state, part.message = "failed", str(error)

    def busy_datasets(self) -> set[str]:
        """What the queue is about to write."""
        with self._lock:
            return {
                part.target.dataset(part.data or part.kind)
                for job in self._load()
                if job.state in ("queued", "running", "confirm")
                for part in job.parts
            }

    def wait(self) -> None:
        if thread := self._thread:
            thread.join(timeout=60)

    def shutdown(self) -> None:
        self._closing = True
        self.wait()
