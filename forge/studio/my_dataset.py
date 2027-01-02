"""What can be done with one dataset of My data, and the work it takes.

Nothing here asks a source by itself: each piece of work starts with a click, runs
in the background, and can be stopped.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore import coverage
from forge.datastore.store import MANIFEST, PART, Dataset, File, Store, StoreError, fingerprint
from forge.getdata import alpaca, engine, standard, use
from forge.getdata.jobs import GetJob, GetKind, GetPart
from forge.getdata.targets import ALL_NAMES, DataTarget
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import adapters, my_inside
from forge.studio.get_data import ProjectData
from forge.studio.my_rows import (
    MINE,
    Held,
    MyDays,
    Pair,
    Reader,
    find,
    free_space,
    kind_of,
    source_name,
)
from forge.studio.my_target import reads_as, target_of

type Action = Literal["look", "convert", "find", "check", "add", "count"]

__all__ = ["reads_as", "target_of"]

_SHOWN = 100
OWN = "own"


class MyMoved(BaseModel):
    """A file that was found again."""

    name: str
    path: str


class MyWork(BaseModel):
    id: str
    action: Action
    state: Literal["running", "done", "failed", "stopped"] = "running"
    done: int = 0
    total: int = 0
    message: str = ""
    # Look: the days the source has, and about how large they are.
    days: list[MyDays] = []
    bytes: int | None = None
    # Find: what was found, and how many files are still not.
    found: list[MyMoved] = []
    count: int = 0
    lost: int = 0
    # Files with the right name and other content. They are never accepted.
    different: list[str] = []


class MyNote(BaseModel):
    """What a conversion found odd in one file. Nothing was changed because of it."""

    day: str
    text: str


class MyMade(BaseModel):
    """What was compared when the Standard format was made."""

    files: int
    rows: int
    notes: list[MyNote]
    # All of them, when only the first are listed.
    noted: int


class MyAbout(BaseModel):
    """What the panel says besides the row and the files."""

    # Their names in ``data(...)``; the two can differ.
    original: str | None
    standard: str | None
    # Whether days can be asked for here, or why not.
    can_get: bool
    why: str
    # Get data, filled in for this kind, market and source.
    get_data: str
    # The source's own page, for data that comes from there.
    source_page: str
    # About how large one day is.
    day_bytes: int
    missing_bytes: int
    converter: Literal["ready", "absent", "none"]
    # Why the program that converts this cannot be used now.
    program: Literal["", "missing", "old"] = ""
    # What only the original has.
    only: str = ""
    # Days of the original without a standard format.
    unconverted: list[MyDays]
    # About how much room their standard format needs; 0 when that is not known.
    standard_bytes: int = 0
    free: int = 0
    made: MyMade | None = None
    own: bool
    # False when it was fetched for a project, and goes with it unless kept.
    keep: bool
    terms: str | None
    works: list[MyWork]


class MyOne(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=220)


class MyWanted(MyOne):
    days: list[MyDays] = Field(min_length=1, max_length=2000)


class MyBegin(MyOne):
    # Convert: only the files with something of these days.
    days: list[MyDays] = Field(default_factory=list[MyDays], max_length=2000)


class MyStop(MyOne):
    action: Action


class MySearch(MyOne):
    folder: str = Field(max_length=4000)


class MyOwn(BaseModel):
    """The user's own files, which stay where they are."""

    model_config = ConfigDict(extra="forbid")
    path: str = Field(max_length=4000)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal[
        "trades",
        "order-book",
        "bars",
        "quotes",
        "funding",
        "open-interest",
        "liquidations",
        "other",
    ]
    first: date | None = None
    last: date | None = None


class MyFolder(BaseModel):
    path: str
    parent: str | None
    folders: list[str]
    files: list[str]
    # Where to begin: the home folder and other disks.
    places: list[str]


def _runs(days: list[MyDays]) -> list[coverage.Run]:
    return coverage.merged(coverage.run(d.first, d.last) for d in days if d.first <= d.last)


def _shown(runs: list[coverage.Run]) -> list[MyDays]:
    return [MyDays(first=a, last=b) for a, b in coverage.dates(runs)]


def _made(dataset: Dataset) -> MyMade | None:
    files = sorted(dataset.latest.files, key=lambda file: file.start_time or 0)
    if not standard.noted(dataset):
        return None
    notes = [
        MyNote(day=str(coverage.extra(file, "key") or ""), text=str(text))
        for file in files
        for text in cast("list[object]", coverage.extra(file, "warnings") or [])
    ]
    rows = sum(file.rows or 0 for file in files)
    return MyMade(files=len(files), rows=rows, notes=notes[:_SHOWN], noted=len(notes))


def is_own(dataset: Dataset, data_root: Path) -> bool:
    """Whether these are the user's files: FinThesis neither fetched nor made them."""
    if dataset.source == MINE or dataset.kind != "raw":
        return dataset.source == MINE
    made = [data_root / name for name in ("adapters", "adapters-testing")]
    return not any(
        coverage.extra(f, "url") or any(Path(f.path).is_relative_to(folder) for folder in made)
        for v in dataset.versions
        for f in v.files
    )


def adapter_folder(store: Store, dataset: Dataset, data_root: Path) -> Path | None:
    """The folder that the adapters' own program made this original in."""
    if dataset.kind != "raw":
        return None
    roots = [(data_root / name).resolve() for name in ("adapters", "adapters-testing")]
    for folder in store.location(dataset, dataset.latest.files[0]).resolve().parents:
        if folder in roots or not any(folder.is_relative_to(root) for root in roots):
            return None
        if (folder / MANIFEST).is_file():
            return folder
    return None


class Works:
    """Pieces of work in the background, one of each action for a row."""

    def __init__(self, testing: bool) -> None:
        self.testing = testing
        self._lock = threading.RLock()
        self._works: dict[tuple[str, str], MyWork] = {}
        self._threads: dict[tuple[str, str], threading.Thread] = {}
        self._stop: set[tuple[str, str]] = set()

    def of(self, identity: str) -> list[MyWork]:
        with self._lock:
            return [w.model_copy(deep=True) for w in self._works.values() if w.id == identity]

    def running(self) -> list[MyWork]:
        """What others must wait for. Counting only reads, and can go on another time."""
        with self._lock:
            works = self._works.values()
            return [w for w in works if w.state == "running" and w.action != "count"]

    def start(
        self, identity: str, action: Action, work: Callable[[MyWork, Callable[[], bool]], None]
    ) -> MyWork:
        key = (identity, action)
        with self._lock:
            if (now := self._works.get(key)) and now.state == "running":
                return now.model_copy(deep=True)
            self._stop.discard(key)
            state = self._works[key] = MyWork(id=identity, action=action)

            def go() -> None:
                try:
                    # A thread does not inherit which registry Studio was opened on.
                    with database_environment(testing=self.testing):
                        work(state, lambda: key in self._stop)
                    state.state = "stopped" if key in self._stop else "done"
                except engine.Stopped:
                    state.state = "stopped"
                except FinThesisError as error:
                    stopped = key in self._stop
                    state.state = "stopped" if stopped else "failed"
                    state.message = "" if stopped else str(error)
                except (httpx.HTTPError, OSError) as error:
                    state.state, state.message = "failed", _why(error)
                except Exception as error:  # Whatever happens, the page must hear of it.
                    state.state, state.message = "failed", f"It failed ({type(error).__name__})."

            self._threads[key] = thread = threading.Thread(target=go, daemon=True)
            thread.start()
            return state.model_copy(deep=True)

    def stop(self, identity: str, action: Action) -> None:
        with self._lock:
            key = (identity, action)
            if key in self._works and self._works[key].state == "running":
                self._stop.add(key)

    def forget(self, identity: str, action: Action) -> None:
        with self._lock:
            if (work := self._works.get((identity, action))) and work.state != "running":
                del self._works[identity, action]

    def wait(self, seconds: float = 60) -> None:
        for thread in list(self._threads.values()):
            thread.join(timeout=seconds)

    def shutdown(self) -> None:
        with self._lock:
            self._stop |= self._works.keys()
        self.wait(5)


def _why(error: Exception) -> str:
    if isinstance(error, httpx.HTTPError) and not isinstance(error, httpx.HTTPStatusError):
        return "The source could not be reached. Your data is unchanged."
    said = engine.why(error)
    return said[:1].upper() + said[1:] + "."


class One:
    """The actions for one row of My data."""

    def __init__(
        self,
        context: ApplicationContext,
        data: ProjectData,
        programs: adapters.Downloads | None = None,
    ) -> None:
        self.context = context
        self.reader = Reader(data.store)
        self.data = data
        self.programs = programs
        self.standard = adapters.standard(context)
        self.works = Works(context.testing)
        # Found again, and waiting for the user to save it.
        self._places: dict[str, dict[tuple[str, str], dict[str, Path]]] = {}
        data.downloads.arrived = self.arrived

    @property
    def root(self) -> Path:
        return self.context.paths.data_root

    def pair(self, identity: str) -> Pair:
        return find(self.reader, identity)

    def _original(self, identity: str) -> Held:
        held = self.pair(identity).original
        if not held:
            raise FinThesisError("The original files are not here.")
        return held

    # What can be done

    def about(self, identity: str) -> MyAbout:
        pair = self.pair(identity)
        main = pair.main
        dataset, days = main.dataset, main.coverage
        asked = target_of(dataset)
        own = all(is_own(held.dataset, self.root) for held in pair.both)
        split = "-split-" in dataset.name
        # Files kept by the adapters' program can also be named like Get data's.
        elsewhere = adapter_folder(self.reader.store(), dataset, self.root) is not None
        why = ""
        if own:
            why = "These are your own files, so there is no source to ask."
        elif split:
            why = (
                "Prices adjusted for splits change with every split, so they are always "
                "fetched whole. Choose the new days in Get data."
            )
        elif elsewhere or not asked:
            why = f"New days of this data come from the page of {source_name(dataset.source)}."
        count = coverage.count(days.days)
        each = sum(f.bytes for f in dataset.latest.files) // count if count else 0
        left: list[coverage.Run] = []
        if pair.original and kind_of(dataset)[1]:
            made = pair.standard.coverage.days if pair.standard else []
            left = coverage.without(days.days, made)
        offer = self._offer(pair)
        size = 0
        if offer and pair.original:
            done = pair.standard.dataset if pair.standard else None
            files = standard.left(pair.original.dataset, done)
            size = round(sum(file.bytes for file in files) * offer.size)
            if not done or standard.noted(done):
                left = coverage.merged(d for file in files if (d := coverage.touched(file)))
        program = "" if offer else self._needed(pair)
        return MyAbout(
            only=offer.only if offer else "",
            original=pair.original.dataset.name if pair.original else None,
            standard=pair.standard.dataset.name if pair.standard else None,
            can_get=not why,
            why=why,
            get_data="" if own or not asked or elsewhere else self._prefilled(main, asked),
            source_page="" if own or dataset.source not in ALL_NAMES else dataset.source,
            day_bytes=each,
            missing_bytes=each * coverage.count(days.missing),
            converter=self.converter(pair),
            program=program,
            unconverted=_shown(left),
            standard_bytes=size,
            free=free_space(self.root),
            made=_made(pair.standard.dataset) if pair.standard else None,
            own=own,
            keep=any(use.keeps(held.dataset.model_extra) for held in pair.both),
            terms=dataset.terms,
            works=self.works.of(identity),
        )

    def _prefilled(self, held: Held, asked: tuple[DataTarget, GetKind, str]) -> str:
        """The address of Get data with this kind, market and source chosen."""
        target, kind, data = asked
        parts = [target.base, target.quote or "", target.type, target.settle or "", ""]
        # An expiry is not in the dataset, so a dated future is searched for by hand.
        known = target.base and target.type in ("spot", "perpetual")
        values = {"kind": kind, "i": "|".join(str(p) for p in parts) if known else ""}
        if target.type == "stock":
            values["i"] = f"stock|{target.symbol}"
        if step := re.search(r"-(1m|5m|15m|1h|4h|1d)\b", data):
            values["every"] = step[1]
        if held.coverage.days:
            first = date.fromordinal(held.coverage.days[0][0])
            values |= {
                "from": str(first - timedelta(days=30)),
                "to": str(first - timedelta(days=1)),
            }
        return "/get-data?" + urlencode({k: v for k, v in values.items() if v})

    def converter(self, pair: Pair) -> Literal["ready", "absent", "none"]:
        if not kind_of(pair.main.dataset)[1]:
            return "none"
        if not pair.original:
            return "absent"
        dataset = pair.original.dataset
        if dataset.source == "alpaca" and dataset.type.startswith("bars") and target_of(dataset):
            return "ready"
        if self._offer(pair):
            return "ready"
        if adapter_folder(self.reader.store(), dataset, self.root):
            return "ready" if adapters.program(self.context) else "absent"
        return "absent"

    def _offer(self, pair: Pair) -> standard.Converts | None:
        """How ``finthesis-adapters`` converts what Get data downloaded."""
        if not pair.original:
            return None
        dataset = pair.original.dataset
        if adapter_folder(self.reader.store(), dataset, self.root):
            return None
        return self.standard.offer(dataset)

    def _needed(self, pair: Pair) -> Literal["", "missing", "old"]:
        if not pair.original:
            return ""
        dataset = pair.original.dataset
        if adapter_folder(self.reader.store(), dataset, self.root):
            return ""
        found = self.standard.needed(dataset.source, dataset.type)
        return found if found in ("missing", "old") else ""

    # Days

    def get(self, body: MyWanted) -> GetJob:
        about = self.about(body.id)
        if not about.can_get:
            raise FinThesisError(about.why)
        dataset = self._original(body.id).dataset
        asked = target_of(dataset)
        assert asked
        self._idle(dataset.name)
        target, kind, data = asked
        runs = coverage.dates(_runs(body.days))
        if not runs:
            raise FinThesisError("Choose at least one day.")
        self.works.forget(body.id, "look")
        return self.data.downloads.add(
            GetJob(
                source=dataset.source,
                parts=[GetPart(target=target, kind=kind, data=data, dataset=dataset.name)],
                first=runs[0][0],
                last=runs[-1][1],
                only=runs,
            )
        )

    def _idle(self, name: str) -> None:
        busy = self.data.busy()
        if busy is None or name in busy:
            raise FinThesisError("A download is using it. Wait for it, or stop it first.")

    def look(self, identity: str) -> MyWork:
        about = self.about(identity)
        if not about.can_get:
            raise FinThesisError(about.why)
        held = self._original(identity)
        asked = target_of(held.dataset)
        assert asked
        target, _, data = asked
        queue = self.data.downloads
        today = cast("date | None", queue.options.get("today")) or coverage.today()
        last = today - timedelta(days=1)
        first = (
            date.fromordinal(held.coverage.days[-1][1]) + timedelta(days=1)
            if held.coverage.days
            else last - timedelta(days=30)
        )
        settings = cast("HttpSettings | None", queue.options.get("settings"))

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            if target.source == "alpaca":
                days = asyncio.run(
                    alpaca.look(
                        target,
                        first,
                        last,
                        key=queue.alpaca_key(),
                        settings=settings,
                        transport=queue.transport,
                        stopped=stopped,
                    )
                )
                size: int | None = about.day_bytes * len(days)
            else:
                newer = asyncio.run(
                    engine.look(
                        target,
                        data,
                        first,
                        last,
                        settings=settings,
                        transport=queue.transport,
                        stopped=stopped,
                    )
                )
                days, size = newer.days, newer.bytes
            state.days = _shown(coverage.merged((d.toordinal(), d.toordinal()) for d in days))
            state.count, state.bytes = len(days), size

        return self.works.start(identity, "look", work)

    # Format

    def convert(self, identity: str, days: list[MyDays] | None = None) -> MyWork:
        pair = self.pair(identity)
        if self.converter(pair) != "ready" or not pair.original:
            raise FinThesisError("The converter for this data isn't ready yet.")
        dataset = pair.original.dataset
        self._idle(dataset.name)
        folder = adapter_folder(self.reader.store(), dataset, self.root)
        offered = self._offer(pair) is not None
        runs = _runs(days) if days else None

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            def shown(done: int, total: int) -> None:
                state.done, state.total = done, total

            if offered:
                state.count = self.standard.convert(dataset.name, stopped, shown, runs).files
                return
            if folder:
                if not self.programs:
                    raise FinThesisError("The converter for this data isn't ready yet.")
                self.programs.convert(folder, stopped)
                return
            state.count = alpaca.convert(
                self.reader.store(),
                self.root,
                dataset.name,
                self.data.downloads.folder,
                stopped,
                shown,
            )

        return self.works.start(identity, "convert", work)

    # Files

    def check(self, identity: str) -> MyWork:
        pair = self.pair(identity)

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            store = self.reader.store()
            for name in dict.fromkeys(held.dataset.name for held in pair.both):
                store.check(name, full=True)
            # Older versions may miss files that the user deleted.
            newest = [store.load(h.dataset.name, h.dataset.kind) for h in pair.both]
            states = [store.state(dataset, dataset.latest) for dataset in newest]
            state.message = (
                "Some files were not found."
                if "missing" in states
                else "Some files have changed."
                if "changed" in states
                else "Every file is here and unchanged."
            )

        return self.works.start(identity, "check", work)

    def count(self, identity: str) -> MyWork:
        """Read the files that were not read yet, for their rows and size."""
        self.pair(identity)

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            tried: set[str] = set()
            # Files can arrive while others are being read.
            while True:
                store, both = self.reader.store(), self.pair(identity).both
                left = {
                    file.fingerprint
                    for held in both
                    for file in held.dataset.latest.files
                    if my_inside.counted(store, held.dataset, file) is None
                }
                if left <= tried:
                    return
                tried |= left
                for held in both:

                    def shown(done: int, total: int) -> None:
                        state.done, state.total = done, total

                    my_inside.count(self.reader.store, held.dataset, stopped, shown)

        return self.works.start(identity, "count", work)

    def arrived(self, names: list[str]) -> None:
        """New downloads are counted by themselves. Older data waits for a click."""
        for name in names:
            with contextlib.suppress(FinThesisError, OSError):
                self.count(self.pair(f"raw/{name}").id)

    def held(self, identity: str, format: Literal["original", "standard"]) -> Dataset:
        pair = self.pair(identity)
        found = pair.original if format == "original" else pair.standard
        if not found:
            raise FinThesisError("This format is not here.")
        return found.dataset

    def open_folder(self, identity: str) -> None:
        held = self.pair(identity).main
        folder = self.reader.store().location(held.dataset, held.dataset.latest.files[0]).parent
        program = shutil.which("xdg-open") or shutil.which("open")
        screen = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        if not program or not (screen or program.endswith("/open")) or not folder.is_dir():
            raise FinThesisError(f"This folder cannot be opened from here: {folder}")
        subprocess.Popen(
            [program, str(folder)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def _lost(self, pair: Pair) -> dict[str, list[tuple[Held, File]]]:
        """Files that are not where they were, by fingerprint."""
        store = self.reader.store()
        lost: dict[str, list[tuple[Held, File]]] = {}
        for held in pair.both:
            for path, file in {
                f.path: (store.location(held.dataset, f), f)
                for v in held.dataset.versions
                for f in v.files
                if not coverage.extra(f, "deleted")
            }.values():
                try:
                    if path.stat().st_size == file.bytes:
                        continue
                except OSError:
                    pass
                lost.setdefault(file.fingerprint, []).append((held, file))
        return lost

    def search(self, body: MySearch) -> MyWork:
        """Look for moved files: first by their size, then by what is in them."""
        folder = self.allowed(body.folder)
        if not folder.is_dir():
            raise FinThesisError("Choose a folder.")
        lost = self._lost(self.pair(body.id))
        if not lost:
            raise FinThesisError("Every file is where it was.")
        sizes = {file.bytes for wanted in lost.values() for _, file in wanted}
        names = {Path(file.path).name: file.bytes for w in lost.values() for _, file in w}
        self._places.pop(body.id, None)

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            places: dict[str, Path] = {}
            state.total = len(lost)
            for where, folders, files in os.walk(folder):
                folders[:] = [name for name in folders if not name.startswith(".")]
                for name in files:
                    if stopped():
                        raise engine.Stopped
                    path = Path(where) / name
                    try:
                        if path.is_symlink() or not path.is_file():
                            continue
                        same = path.stat().st_size in sizes and fingerprint(path) or ""
                    except OSError:
                        continue
                    if same in lost:
                        # Of two identical files, the one with the old name.
                        old = {Path(file.path).name for _, file in lost[same]}
                        if same not in places or (name in old and places[same].name not in old):
                            places[same] = path
                    elif name in names and len(state.different) < _SHOWN:
                        state.different.append(str(path))
                state.done = len(places)
            kept: dict[tuple[str, str], dict[str, Path]] = {}
            for same, path in places.items():
                for held, file in lost[same]:
                    key = (held.dataset.kind, held.dataset.name)
                    kept.setdefault(key, {})[file.path] = path
            self._places[body.id] = kept
            state.count, state.lost = len(places), len(lost) - len(places)
            state.found = [
                MyMoved(name=path.name, path=str(path)) for path in list(places.values())[:_SHOWN]
            ]

        return self.works.start(body.id, "find", work)

    def save(self, identity: str) -> int:
        """Remember the new places that were found."""
        places = self._places.pop(identity, None)
        if not places:
            raise FinThesisError("Look for the files first.")
        store = self.reader.store()
        saved = sum(store.relocate(name, kind, found) for (kind, name), found in places.items())
        self.works.forget(identity, "find")
        return saved

    # The user's own folders and files

    def places(self) -> list[Path]:
        found = [Path.home(), Path("/mnt"), Path("/media"), Path("/run/media"), Path("/Volumes")]
        return [p for p in dict.fromkeys([*found, self.root]) if p.is_dir()]

    def allowed(self, text: str) -> Path:
        path = Path(text).expanduser() if text else Path.home()
        path = path.resolve()
        if not any(path.is_relative_to(place.resolve()) for place in self.places()):
            raise FinThesisError("Choose something in your home folder or on another disk.")
        return path

    def folder(self, text: str) -> MyFolder:
        path = self.allowed(text)
        if not path.is_dir():
            raise FinThesisError("There is no such folder.")
        folders: list[str] = []
        files: list[str] = []
        try:
            for entry in os.scandir(path):
                if not entry.name.startswith("."):
                    (folders if entry.is_dir() else files).append(entry.name)
        except OSError:
            raise FinThesisError("This folder cannot be opened.") from None
        try:
            parent: str | None = str(self.allowed(str(path.parent)))
        except FinThesisError:
            parent = None
        return MyFolder(
            path=str(path),
            parent=parent if parent != str(path) else None,
            folders=sorted(folders, key=str.lower)[:1000],
            files=sorted(files, key=str.lower)[:_SHOWN],
            places=[str(place) for place in self.places()],
        )

    def add_own(self, body: MyOwn) -> MyWork:
        path = self.allowed(body.path)
        if not path.exists():
            raise FinThesisError("There is nothing at that place.")
        if (body.first is None) != (body.last is None):
            raise FinThesisError("Give both the first and the last day, or none.")
        if body.first and body.last and body.last < body.first:
            raise FinThesisError("The last day is before the first.")
        title = body.name.strip()
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if not PART.fullmatch(slug):
            raise FinThesisError("Use letters or digits in the name.")
        name = f"{MINE}/{slug}"
        store = self.reader.store()
        if (store.folder("raw", name) / MANIFEST).is_file():
            raise FinThesisError(f"You already have {title}. Choose another name.")

        def said(extra: dict[str, object]) -> None:
            extra["title"] = title
            extra.pop("dates", None)
            if body.first:
                extra["dates"] = {"first": str(body.first), "last": str(body.last)}

        def work(state: MyWork, stopped: Callable[[], bool]) -> None:
            try:
                added = store.add(path, name=name, type=body.kind, origin=MINE)
            except StoreError as error:
                raise FinThesisError(str(error)) from None
            store.note(name, added.dataset.kind, said)
            state.message = f"{added.dataset.kind}/{name}"

        return self.works.start(OWN, "add", work)
