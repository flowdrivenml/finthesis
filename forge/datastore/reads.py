"""Which files a notebook read, so that a later run can say what is different.

Each notebook has a small list in its project, ``.reads/<notebook>.json``: names,
fingerprints and days, never the data. What it says stays until a result is saved
or the user chooses the new files.
"""

from __future__ import annotations

import fcntl
import json
import os
import sys
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from . import coverage
from .store import MANIFEST, Dataset, File, StoreError, fingerprint, is_deleted

FOLDER = ".reads"
_MOST = 100  # reads of one notebook that are kept
_DAY = coverage.DAY


class ReadFile(BaseModel):
    name: str
    fingerprint: str
    bytes: int
    first: date | None
    last: date | None
    # Whether the source, or a converter, can give it again.
    again: bool


class Read(BaseModel):
    """What was asked for, and the files that answered it."""

    kind: Literal["raw", "canonical"]
    name: str
    version: int | None = None
    start: int | None = None
    end: int | None = None
    # Notebooks from Get data read original files one day at a time.
    days: list[date] | None = None
    files: list[ReadFile] = Field(default_factory=list[ReadFile])
    # A saved result has limited room: files that are only counted.
    omitted: int = 0

    @property
    def key(self) -> str:
        return json.dumps(
            [self.kind, self.name, self.version, self.start, self.end, self.days is not None]
        )


class Note(Read):
    at: str
    use: Literal["same", "new"] = "new"
    # The saved result these files belong to.
    result: str | None = None

    @property
    def than(self) -> str:
        return "the saved result" if self.result else "this notebook read before"


class Notes(BaseModel):
    finthesis: Literal[1] = 1
    notebook: str
    reads: list[Note] = Field(default_factory=list[Note])


@dataclass(frozen=True)
class Lost:
    name: str
    why: Literal["deleted", "changed", "missing"]
    again: bool


def _described(dataset: Dataset, file: File) -> ReadFile:
    span = coverage.touched(file)
    first, last = coverage.dates([span])[0] if span else (None, None)
    return ReadFile(
        name=Path(file.path).name,
        fingerprint=file.fingerprint,
        bytes=file.bytes,
        first=first,
        last=last,
        again=dataset.kind == "canonical" or bool(coverage.extra(file, "url")),
    )


def _of_day(file: File, day: date) -> bool:
    if file.start_time is None or file.end_time is None:
        return True
    start = (day.toordinal() - coverage.EPOCH) * _DAY
    return file.start_time < start + _DAY and file.end_time >= start


def _holds(file: ReadFile, day: date) -> bool:
    return file.first is None or file.last is None or file.first <= day <= file.last


def current(dataset: Dataset, read: Read) -> list[File]:
    """The files that answer the same question today."""
    files = [f for f in dataset.version(read.version).files if not is_deleted(f)]
    if read.days is not None:
        return [f for f in files if any(_of_day(f, day) for day in read.days)]
    return [
        f
        for f in files
        if f.start_time is None
        or f.end_time is None
        or (
            (read.end is None or f.start_time < read.end)
            and (read.start is None or f.end_time >= read.start)
        )
    ]


# What is different


def _runs(read: Read, files: Iterable[ReadFile]) -> list[coverage.Run]:
    runs = coverage.merged(
        coverage.run(f.first, f.last) for f in files if f.first is not None and f.last is not None
    )
    if read.days is not None:
        return coverage.common(runs, [coverage.run(day, day) for day in read.days])
    low = coverage.day_of(read.start) if read.start is not None else 1
    high = coverage.day_of(read.end - 1) if read.end is not None else date.max.toordinal()
    return coverage.common(runs, [(low, high)])


def span(read: Read) -> str:
    """The first and last day that was read, when the files say it."""
    runs = coverage.dates(_runs(read, read.files))
    return f"{runs[0][0]} to {runs[-1][1]}" if runs else ""


def _many(number: int, what: str, word: str) -> str:
    return f"{number:,} {what} {word}{'' if number == 1 else 's'}"


def difference(read: Read, now: Sequence[ReadFile]) -> str:
    """Such as ``31 more days``; empty when these are the same files."""
    had, has = {f.fingerprint for f in read.files}, {f.fingerprint for f in now}
    if had == has or read.omitted:
        return ""
    gone = [f for f in read.files if f.fingerprint not in has]
    new = [f for f in now if f.fingerprint not in had]
    found: list[str] = []
    if any(f.first is None for f in (*gone, *new)):
        if len(new) > len(gone):
            found.append(_many(len(new) - len(gone), "more", "file"))
        if len(gone) > len(new):
            found.append(_many(len(gone) - len(new), "fewer", "file"))
        if both := min(len(gone), len(new)):
            found.append(_many(both, "different", "file"))
    else:
        before, after = _runs(read, read.files), _runs(read, now)
        if more := coverage.count(coverage.without(after, before)):
            found.append(_many(more, "more", "day"))
        if fewer := coverage.count(coverage.without(before, after)):
            found.append(_many(fewer, "fewer", "day"))
        # Other contents for days that were read before.
        if changed := sum(bool(coverage.common(_runs(read, [f]), before)) for f in new):
            found.append(_many(changed, "different", "file"))
        elif not found:
            found.append(_many(len(gone) or len(new), "different", "file"))
    return " and ".join([", ".join(found[:-1]), found[-1]] if len(found) > 1 else found)


def now(dataset: Dataset, read: Read) -> list[ReadFile]:
    return [_described(dataset, file) for file in current(dataset, read)]


def compared(dataset: Dataset, read: Read, than: str = "the saved result") -> str:
    said = difference(read, now(dataset, read))
    return f"This now reads {said} than {than}." if said else ""


# The same files again


def same(
    folder: Path, dataset: Dataset, files: Iterable[ReadFile]
) -> tuple[list[Path], list[Lost]]:
    """Where exactly these files are now, by fingerprint, and which are gone."""
    known: dict[str, list[File]] = {}
    names: dict[str, list[File]] = {}
    for version in reversed(dataset.versions):
        for file in version.files:
            known.setdefault(file.fingerprint, []).append(file)
            names.setdefault(Path(file.path).name, []).append(file)
    found: list[tuple[int, str, Path]] = []
    lost: list[Lost] = []
    for wanted in files:
        entries = known.get(wanted.fingerprint, [])
        path = next((p for f in entries if (p := _intact(folder / f.path, f))), None)
        if path:
            found.append((entries[0].start_time or 0, str(path), path))
            continue
        if any(is_deleted(f) for f in entries):
            why = "deleted"
        elif any((folder / f.path).exists() for f in (*entries, *names.get(wanted.name, []))):
            why = "changed"
        else:
            why = "missing" if entries else "deleted"
        lost.append(Lost(wanted.name, why, wanted.again))
    return [path for _, _, path in sorted(found)], lost


def _intact(path: Path, file: File) -> Path | None:
    try:
        stat = path.stat()
        if stat.st_size == file.bytes and (
            stat.st_mtime_ns == file.mtime_ns or fingerprint(path) == file.fingerprint
        ):
            return path
    except OSError:
        pass
    return None


def explained(kind: str, lost: Sequence[Lost]) -> str:
    """Which files are gone, and whether they can be had again."""
    if not lost:
        return ""
    parts: list[str] = []
    for why in ("deleted", "changed", "missing"):
        if names := [f.name for f in lost if f.why == why]:
            shown = ", ".join(names[:3]) + (f" and {len(names) - 3:,} more" if names[3:] else "")
            verb = {"deleted": "deleted", "changed": "changed", "missing": "not found"}[why]
            parts.append(f"{shown} {'was' if len(names) == 1 else 'were'} {verb}.")
    again = sum(f.again for f in lost)
    way = "converted" if kind == "canonical" else "downloaded"
    if not again:
        parts.append(f"FinThesis cannot get {'it' if len(lost) == 1 else 'them'} again.")
    else:
        which = "It" if len(lost) == 1 else "They" if again == len(lost) else f"{again:,} of them"
        parts.append(f"{which} can be {way} again. Only an identical file counts as the same.")
    return " ".join(parts)


# The list of one notebook


def running() -> tuple[Path, str] | None:
    """The project and notebook whose code is running, or None outside of one."""
    managed = os.environ.get("FINTHESIS_RESEARCH_PROJECT_DIR")
    session = os.environ.get("JPY_SESSION_NAME")
    if managed and session:
        # Jupyter runs cells that have no file; it names the notebook instead.
        for notebook in (Path(managed) / session, Path(managed) / "notebooks" / Path(session).name):
            if notebook.suffix == ".ipynb" and notebook.is_file():
                return _place(notebook, Path(managed))
    frame = sys._getframe(1)  # pyright: ignore[reportPrivateUsage]
    while frame:
        file = frame.f_globals.get("__file__")
        if isinstance(file, str) and file.endswith((".py", ".ipynb")):
            path = Path(file).absolute()
            for folder in path.parents:
                if (folder / "project.toml").is_file() and (folder / "notebooks") in path.parents:
                    return folder, path.relative_to(folder).as_posix()
            if managed and frame.f_globals.get("__name__") == "__main__" and path.is_file():
                return _place(path, Path(managed))
        frame = frame.f_back
    return None


def _place(path: Path, project: Path) -> tuple[Path, str]:
    # An imported project's own files may be in a folder outside it.
    if path.is_relative_to(project) and ".." not in path.parts:
        return project, path.relative_to(project).as_posix()
    return project, "source/" + path.name


def _file(project: Path, notebook: str) -> Path:
    path = Path(notebook)
    if path.is_absolute() or ".." in path.parts:
        raise StoreError("Choose a notebook of that project.")
    return project / FOLDER / f"{notebook}.json"


def load(project: Path, notebook: str) -> Notes:
    file = _file(project, notebook)
    try:
        return Notes.model_validate_json(file.read_bytes())
    except FileNotFoundError:
        return Notes(notebook=notebook)
    except ValidationError as error:
        raise OSError(f"{file} cannot be read.") from error


def every(project: Path) -> Generator[Notes]:
    for file in sorted((project / FOLDER).rglob("*.json")):
        try:
            yield Notes.model_validate_json(file.read_bytes())
        except (OSError, ValidationError):
            continue


@contextmanager
def changing(project: Path, notebook: str) -> Generator[Notes]:
    """The notes of one notebook, written back when they are different."""
    file = _file(project, notebook)
    file.parent.mkdir(parents=True, exist_ok=True)
    lock = os.open(file.parent, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        notes = load(project, notebook)
        before = notes.model_dump_json()
        yield notes
        if notes.model_dump_json() == before:
            return
        kept = sorted(notes.reads, key=lambda n: n.at)
        notes.reads = kept[-_MOST:]
        temporary = file.with_name(f".{file.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(notes.model_dump_json(indent=1) + "\n")
            os.replace(temporary, file)
        finally:
            temporary.unlink(missing_ok=True)
    finally:
        os.close(lock)


# What this process has read, for a result that is saved from it.
_session: dict[tuple[str, str], Read] = {}
_said: set[str] = set()


def _say(text: str) -> None:
    if text not in _said:
        _said.add(text)
        print(text)


def _where(at: tuple[Path, str] | None) -> str:
    return "" if at is None else f"{at[0]}/{at[1]}"


def _remember(at: tuple[Path, str] | None, read: Read) -> None:
    key = (_where(at), read.key)
    held = _session.get(key)
    _session[key] = _with_days(held, read) if held and read.days else read


def _with_days(held: Read, read: Read) -> Read:
    """One list for every day that was read, the newest answer for each."""
    days = read.days or []
    left = [d for d in held.days or [] if d not in days]
    files = {f.fingerprint: f for f in held.files if any(_holds(f, d) for d in left)}
    files |= {f.fingerprint: f for f in read.files}
    return read.model_copy(update={"days": sorted({*left, *days}), "files": list(files.values())})


def in_session(project: Path, notebook: str | None) -> list[Read]:
    """What the notebook, or code that belongs to no notebook, has read so far."""
    wanted = {"", *([f"{project}/{notebook}"] if notebook else [])}
    return [_session[key].model_copy(deep=True) for key in sorted(_session) if key[0] in wanted]


def chosen(folder: Path, dataset: Dataset, asked: Read) -> list[Path] | None:
    """The same files as before if the user chose them, else None for the newest."""
    at = running()
    if at is None:
        return None
    try:
        note = next((n for n in load(*at).reads if n.key == asked.key), None)
    except OSError as error:
        _say(f"What this notebook read before is not known: {error}")
        return None
    if note is None or note.use != "same" or note.omitted:
        return None
    files = note.files
    if asked.days is not None:
        if not set(asked.days) <= set(note.days or []):
            return None
        files = [f for f in files if any(_holds(f, day) for day in asked.days)]
    paths, lost = same(folder, dataset, files)
    if lost:
        raise StoreError(
            f"The files of {'the saved result' if note.result else 'the earlier run'} are not "
            f"all here. {explained(dataset.kind, lost)} Or choose the new files in My data."
        )
    _remember(at, asked.model_copy(update={"files": files}))
    if compared(dataset, asked.model_copy(update={"files": files})):
        before = "the saved result" if note.result else "before"
        _say(f"{dataset.name}: reading the same files as {before}, as you chose in My data.")
    return paths


def noted(dataset: Dataset, asked: Read, files: Iterable[File]) -> None:
    """Note what was read, and say what is different from before. Never stops a read."""
    at = running()
    read = asked.model_copy(update={"files": [_described(dataset, f) for f in files]})
    _remember(at, read)
    if at is None:
        return
    try:
        with changing(*at) as notes:
            moment = datetime.now(UTC).isoformat(timespec="seconds")
            index = next((i for i, n in enumerate(notes.reads) if n.key == read.key), None)
            if index is None:
                notes.reads.append(Note(**read.model_dump(), at=moment))
                return
            note = notes.reads[index]
            if read.days is None:
                before: Read = note
            else:
                known = [d for d in read.days if d in (note.days or [])]
                if len(known) < len(read.days):
                    fresh = read.model_copy(
                        update={"days": [d for d in read.days if d not in known]}
                    )
                    both = _with_days(note, fresh)
                    notes.reads[index] = note.model_copy(
                        update={"days": both.days, "files": both.files, "at": moment}
                    )
                before = read.model_copy(
                    update={
                        "days": known,
                        "files": [f for f in note.files if any(_holds(f, d) for d in known)],
                    }
                )
                if not known:
                    return
            if note.omitted:
                return
            if said := difference(before, read.files):
                _say(
                    f"{dataset.name}: this now reads {said} than {note.than}. "
                    "Choose which files to use in My data."
                )
    except OSError as error:
        _say(f"What this notebook reads could not be noted: {error}")


def day_files(folder: str | Path, day: date | None) -> list[Path] | None:
    """For notebooks from Get data: the files of one day, or of the whole dataset when
    ``day`` is None. None back means: look yourself."""
    folder = Path(folder)
    try:
        dataset = Dataset.model_validate_json((folder / MANIFEST).read_bytes())
    except (OSError, ValidationError):
        return None
    asked = Read(kind=dataset.kind, name=dataset.name, days=None if day is None else [day])
    if (paths := chosen(folder, dataset, asked)) is not None:
        return paths
    if files := current(dataset, asked):
        noted(dataset, asked, files)
    return None


# Saved results


def saved(project: Path, notebook: str, reads: Iterable[Read], result: str, use: str) -> None:
    """These files, which a result holds, are what the notebook is compared with."""
    moment = datetime.now(UTC).isoformat(timespec="seconds")
    with changing(project, notebook) as notes:
        kept = {n.key: n for n in notes.reads}
        for read in reads:
            if not read.omitted:
                kept[read.key] = Note.model_validate(
                    {**read.model_dump(), "at": moment, "use": use, "result": result}
                )
        notes.reads = list(kept.values())


def fitted(reads: list[Read], most: int) -> list[Read]:
    """Reads that fit in ``most`` bytes; of the largest only the number of files stays."""
    kept = list(reads)
    sizes = [len(read.model_dump_json()) for read in kept]
    while sum(sizes) > most and any(read.files for read in kept):
        i = sizes.index(max(sizes))
        kept[i] = kept[i].model_copy(update={"files": [], "omitted": len(kept[i].files)})
        sizes[i] = len(kept[i].model_dump_json())
    return kept
