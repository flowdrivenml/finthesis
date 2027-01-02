"""The Standard format of originals that are here, made by ``finthesis-adapters``.

That program says itself what it can convert. It works in a folder of its own, one
original at a time, and a result comes into My data only when it is whole. So a stop
or a failure loses one file at most, and an original is only ever read.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field, ValidationError

from forge.datastore import coverage
from forge.datastore.formats import formats
from forge.datastore.store import MANIFEST, Dataset, File, Store, is_deleted
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock

from . import engine

NAME = "finthesis-adapters"
BUILD = f"cargo build --release --manifest-path ../{NAME}/Cargo.toml"
# What to ask for when the program is not here and cannot say it itself.
_KNOWN = {("binance", "trades"), ("bybit", "trades"), ("bybit", "order-book")}
# Binance's own words for its markets.
_MARKETS = {"linear": "um", "inverse": "cm"}

# missing: not on this computer. old: it answers, but not as this FinThesis needs.
type State = Literal["ready", "missing", "old"]
type Stopped = Callable[[], bool]
type Shown = Callable[[int, int], None]


class Converts(BaseModel):
    """One thing the program can convert, in its own words."""

    source: str
    data: str
    format: str
    markets: list[str]
    event_time: bool
    receive_time: bool
    # How large the result is, compared with the original.
    size: float = Field(gt=0)
    # The day it was last checked with real files; empty when it never was.
    confirmed: str = ""
    # What only the original has, to follow "Only the original has".
    only: str = ""


class _Listed(BaseModel):
    program: Literal["finthesis-adapters"]
    formats: dict[str, int]
    converts: list[Converts]


class Says(NamedTuple):
    state: State
    converts: list[Converts]


class Made(NamedTuple):
    files: int
    # Of those, the ones with something to know about.
    noted: int


def original_of(file: File) -> str | None:
    """The fingerprint of the original that a file was made from, where it is noted."""
    found = coverage.extra(file, "original")
    return found if isinstance(found, str) else None


def left(original: Dataset, made: Dataset | None) -> list[File]:
    """The originals without a result, also those that the source has corrected since."""
    done = {original_of(file) for file in (made.latest.files if made else [])}
    files = [f for f in original.latest.files if not is_deleted(f) and f.fingerprint not in done]
    return sorted(files, key=lambda file: (file.start_time or 0, file.path))


def noted(made: Dataset) -> bool:
    """Whether every result says which original it was made from."""
    return all(original_of(file) for file in made.latest.files)


def within(files: Iterable[File], runs: list[coverage.Run] | None) -> list[File]:
    """The files that have something of these days."""
    if runs is None:
        return list(files)
    return [
        file
        for file in files
        if (days := coverage.touched(file)) and any(a <= days[1] and days[0] <= b for a, b in runs)
    ]


class Standard:
    def __init__(
        self,
        data_root: Path,
        store: Callable[[], Store],
        program: Callable[[], Path | None],
        *,
        folder: str = "adapters",
    ) -> None:
        self.store = store
        self.program = program
        self.out = data_root / folder
        self._said: tuple[tuple[str, int, int], Says] | None = None

    # What there is

    def says(self) -> Says:
        """What the program can do. It is asked again only when it has changed."""
        path = self.program()
        try:
            found = path.stat() if path else None
        except OSError:
            found = None
        if not path or not found:
            return Says("missing", [])
        stamp = (str(path), found.st_mtime_ns, found.st_size)
        if self._said and self._said[0] == stamp:
            return self._said[1]
        says = self._ask(path)
        self._said = (stamp, says)
        return says

    def _ask(self, path: Path) -> Says:
        try:
            answer = subprocess.run([path, "list"], capture_output=True, timeout=10, check=False)
            listed = _Listed.model_validate_json(answer.stdout)
        except (OSError, subprocess.TimeoutExpired, ValidationError):
            return Says("old", [])
        if answer.returncode:
            return Says("old", [])
        ours = formats()
        fits = [
            one
            for one in listed.converts
            if one.format in ours and listed.formats.get(one.format) == ours[one.format].version
        ]
        return Says("ready" if fits and len(fits) == len(listed.converts) else "old", fits)

    def offer(self, dataset: Dataset) -> Converts | None:
        """How the program converts this original, when it does."""
        where = _where(dataset)
        return self.offers(*where) if where else None

    def offers(self, source: str, category: str, data: str) -> Converts | None:
        names = {category, _MARKETS.get(category, category)}
        return next(
            (
                one
                for one in self.says().converts
                if (one.source, one.data) == (source, data) and names & set(one.markets)
            ),
            None,
        )

    def needed(self, source: str, data: str) -> State | None:
        """Why data that can be converted cannot be now, or None when that is not known."""
        if (source, data) not in _KNOWN:
            return None
        state = self.says().state
        return None if state == "ready" else state

    def made(self, name: str) -> Dataset | None:
        store = self.store()
        there = (store.folder("canonical", name) / MANIFEST).is_file()
        return store.load(name, "canonical") if there else None

    # The work

    def convert(
        self,
        name: str,
        stopped: Stopped = lambda: False,
        shown: Shown = lambda done, total: None,
        runs: list[coverage.Run] | None = None,
    ) -> Made:
        """Convert the originals that have no result yet, and say how many that were."""
        store = self.store()
        raw = store.load(name, "raw")
        offer, path = self.offer(raw), self.program()
        if not offer or not path:
            raise FinThesisError("The converter for this data isn't ready yet.")
        made = self.made(name)
        if made and not noted(made):
            raise FinThesisError(
                "Its Standard format was made in another way, and does not say from which "
                "files. Delete that format first, and then make it again."
            )
        _apart(raw.latest.files)
        files = within(left(raw, made), runs)
        warned = 0
        shown(0, len(files))
        if not files:
            return Made(0, 0)
        with self._alone(stopped) as making:
            for number, file in enumerate(files):
                if stopped():
                    raise engine.Stopped
                self._room(file.bytes * offer.size)
                warned += self._one(path, store, raw, file, making / uuid.uuid4().hex, stopped)
                shown(number + 1, len(files))
        return Made(len(files), warned)

    @contextmanager
    def _alone(self, stopped: Stopped) -> Generator[Path]:
        """One conversion at a time, also when two Studios are open."""
        self.out.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                lock = acquire_file_lock(self.out / ".making.lock")
                break
            except OwnershipConflictError:
                if stopped():
                    raise engine.Stopped from None
                time.sleep(0.2)
        with lock:
            making = self.out / ".making"
            # What a conversion that was cut off left behind.
            shutil.rmtree(making, ignore_errors=True)
            making.mkdir()
            try:
                yield making
            finally:
                shutil.rmtree(making, ignore_errors=True)

    def _room(self, size: float) -> None:
        if shutil.disk_usage(self.out).free - size < engine.KEEP_FREE:
            raise FinThesisError(
                "There is not enough room for the Standard format. Studio leaves "
                f"{engine.KEEP_FREE // 1000**3} GB of the disk free. What is finished is kept."
            )

    def _one(
        self,
        path: Path,
        store: Store,
        raw: Dataset,
        file: File,
        work: Path,
        stopped: Stopped,
    ) -> int:
        days = coverage.touched(file)
        if not days:
            raise FinThesisError(f"{Path(file.path).name} does not say its days.")
        ((first, last),) = coverage.dates([days])
        folder = store.folder("raw", raw.name)
        _run([str(path), "convert", str(folder), f"--out={work}", f"--start={first}",
              f"--end={last}"], stopped)  # fmt: skip
        made = work / "canonical" / raw.name
        document = Dataset.model_validate_json((made / MANIFEST).read_bytes())
        (result,) = [f for f in document.latest.files if original_of(f) == file.fingerprint]
        place = self.out / "canonical" / raw.name / Path(result.path).name
        place.parent.mkdir(parents=True, exist_ok=True)
        new = not place.exists()
        os.replace(made / result.path, place)
        said = document.model_dump(mode="json", exclude_none=True)
        said["keep"] = (raw.model_extra or {}).get("keep") is not False
        version = document.latest.model_dump(mode="json", exclude_none=True)
        one = result.model_dump(mode="json", exclude_none=True) | {"path": str(place)}
        said["versions"] = [version | {"version": 1, "files": [one]}]
        adding = work / "adding"
        adding.mkdir()
        (adding / MANIFEST).write_text(json.dumps(said, indent=2))
        try:
            store.add(adding)
        except BaseException:
            if new:
                place.unlink(missing_ok=True)
            raise
        if file.fingerprint not in map(original_of, store.load(raw.name, "canonical").latest.files):
            raise FinThesisError(f"The result of {first} was not added to My data.")
        shutil.rmtree(work)
        return bool(coverage.extra(result, "warnings"))


def _where(dataset: Dataset) -> tuple[str, str, str] | None:
    """The source, the kind of market and the data."""
    if dataset.kind != "raw" or len(dataset.markets) != 1:
        return None
    parts = dataset.markets[0].id.split(":")
    if len(parts) != 3 or parts[0] != dataset.source:
        return None
    return dataset.source, parts[1], dataset.type


def _apart(files: list[File]) -> None:
    """A month and one of its days together would give the same trades twice."""
    last: File | None = None
    for file in sorted(files, key=lambda f: f.start_time or 0):
        if last and (file.start_time or 0) <= (last.end_time or 0) and not is_deleted(file):
            raise FinThesisError(
                f"{Path(last.path).name} and {Path(file.path).name} hold the same days. "
                "Delete one of them first, so that no trade is there twice."
            )
        last = file


def _run(command: list[str], stopped: Stopped) -> None:
    with subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
    ) as process:
        try:
            while True:
                try:
                    _, errors = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if stopped():
                        raise engine.Stopped from None
        finally:
            if process.poll() is None:
                process.terminate()
    if process.returncode:
        said = [line for line in errors.splitlines() if line.startswith("Error: ")]
        reason = said[-1].removeprefix("Error: ") if said else "The converter stopped."
        raise FinThesisError(reason[:1].upper() + reason[1:400])
