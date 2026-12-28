"""Datasets are folders with a ``dataset.json``; the database only indexes them.

``dataset.json`` is written first and the database after it, so the database can
always be rebuilt from the files. Data files are never edited, and only ``cut``
deletes any: files that FinThesis downloaded or made itself, in its own folders.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.shared.database import connection as current_registry
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock
from forge.shared.paths import ProjectPaths

from .formats import check_file, formats

type Kind = Literal["raw", "canonical"]
type State = Literal["ready", "missing", "changed"]

KINDS: tuple[Kind, ...] = ("canonical", "raw")
MANIFEST = "dataset.json"
REMOVED = "dataset.removed.json"
SCHEMA = Path(__file__).with_name("registry.sql")
PART = re.compile(r"[a-z0-9][a-z0-9.\-]*")
LOCK_WAIT_SECONDS = 60.0
# Where FinThesis puts what it downloads and what it makes, inside the data folder.
OURS = tuple(name + ending for name in ("downloads", "adapters") for ending in ("", "-testing"))
DELETING = ".deleting"


class StoreError(FinThesisError):
    """A request the store cannot carry out, with what to do about it."""


class Extra(BaseModel):
    # An adapter may say more than we read; keep what it wrote.
    model_config = ConfigDict(extra="allow")


class Market(Extra):
    id: str
    symbol: str
    instrument: str
    valid_from: int = 0
    valid_to: int | None = None
    base: str | None = None
    quote: str | None = None
    settle: str | None = None
    tick_size: str | None = None
    size_step: str | None = None
    contract_size: str | None = None
    expiry: int | None = None
    strike: str | None = None
    option_type: str | None = None


class File(Extra):
    path: str  # inside the folder, or absolute when the file was left in place
    fingerprint: str = Field(pattern="^sha256:[0-9a-f]{64}$")
    bytes: int = Field(ge=0)
    rows: int | None = None
    start_time: int | None = None
    end_time: int | None = None
    mtime_ns: int | None = None
    origin: str | None = None  # where it was added from


class Version(Extra):
    version: int = Field(ge=1)
    created_at: str
    adapter: str | None = None
    made_from: list[dict[str, Any]] = Field(default_factory=list[dict[str, Any]])
    files: list[File]


class Dataset(Extra):
    finthesis: Literal[1] = 1
    kind: Kind
    name: str
    type: str
    format: str
    source: str
    terms: str | None = None
    markets: list[Market] = Field(default_factory=list[Market])
    versions: list[Version]

    @property
    def latest(self) -> Version:
        return max(self.versions, key=lambda item: item.version)

    def version(self, number: int | None) -> Version:
        if number is None:
            return self.latest
        for item in self.versions:
            if item.version == number:
                return item
        raise StoreError(f"{self.name} has no version {number}.")


class Entry(NamedTuple):
    """One dataset at its latest version, as the database lists it."""

    kind: str
    name: str
    version: int
    type: str
    format: str
    source: str
    start_time: int | None
    end_time: int | None
    rows: int | None
    bytes: int
    state: str
    location: str


@dataclass(frozen=True)
class Cut:
    """What goes from one dataset: everything, or some files of its latest version."""

    kind: Kind
    name: str
    # Paths as dataset.json has them; None for the whole dataset.
    files: frozenset[str] | None = None
    # What dataset.json says afterwards about the days the user deleted.
    deleted: tuple[dict[str, str], ...] = ()


type Stays = Literal["own", "used", "changed"]


@dataclass
class Weighed:
    """What a cut would do. Nothing has changed yet."""

    # Files to delete, with their size and time as they were looked at.
    files: dict[Path, tuple[int, int]] = field(default_factory=dict[Path, tuple[int, int]])
    # Files that stay on the disk, and why.
    stays: dict[Path, Stays] = field(default_factory=dict[Path, Stays])
    token: str = ""

    @property
    def bytes(self) -> int:
        return sum(size for size, _ in self.files.values())


class Freed(NamedTuple):
    bytes: int
    # Files that could not be deleted. They are offered again later.
    failed: list[Path]


class Added(NamedTuple):
    dataset: Dataset
    changed: bool
    warnings: list[str]


def valid_name(name: str) -> str:
    parts = name.split("/")
    if not all(PART.fullmatch(part) and ".." not in part and part != "files" for part in parts):
        raise StoreError(
            "Names use lower case letters, digits, '-', '.' and '/', such as "
            "binance/btcusdt-perp/trades."
        )
    return name


def fingerprint(path: Path) -> str:
    with path.open("rb") as handle:
        return "sha256:" + hashlib.file_digest(handle, "sha256").hexdigest()


def _step(label: str) -> None:
    """A point between two writes; tests stop the process here."""


def _sync_directory(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    _step("manifest written")
    os.replace(temporary, path)
    _sync_directory(path.parent)


def _overlaps(one: File, other: File) -> bool:
    if None in (one.start_time, one.end_time, other.start_time, other.end_time):
        return False
    return one.start_time <= other.end_time and other.start_time <= one.end_time  # type: ignore[operator]


def _key(file: File) -> str | None:
    """What a downloader says a file is, such as the source's own file name."""
    value = (file.model_extra or {}).get("key")
    return value if isinstance(value, str) else None


def is_deleted(file: File) -> bool:
    """Whether the user deleted this file; a version that still names it does not use it."""
    return bool((file.model_extra or {}).get("deleted"))


def _replaces(new: File, old: File) -> bool:
    """A file is replaced by one with its key; without keys, by one covering its dates.

    A source may publish one day in several parts, so dates alone cannot tell
    a second part from a correction.
    """
    if old.origin == new.origin:
        return True
    if _key(new) and _key(old):
        return _key(new) == _key(old)
    return _covers(new, old)


def _covers(new: File, old: File) -> bool:
    if None in (new.start_time, new.end_time, old.start_time, old.end_time):
        return False
    return new.start_time <= old.start_time and old.end_time <= new.end_time  # type: ignore[operator]


class Store:
    def __init__(self, paths: ProjectPaths, *, testing: bool | None = None) -> None:
        testing = current_registry.is_testing() if testing is None else testing
        self.paths = paths
        self.root = paths.data_root / ("store-testing" if testing else "store")
        self.database = current_registry.registry_directory(paths.root) / (
            "datastore_test.sqlite3" if testing else "datastore.sqlite3"
        )

    # Reading

    def folder(self, kind: str, name: str) -> Path:
        return self.root / kind / valid_name(name)

    def load(self, name: str, kind: str | None = None) -> Dataset:
        found = [
            each
            for each in ((kind,) if kind else KINDS)
            if (self.folder(each, name) / MANIFEST).is_file()
        ]
        if not found:
            raise StoreError(
                f"No {kind or ''} dataset named {name}. Run `ft data list` to see what there is, "
                "or `ft data add` to add it.".replace("  ", " ")
            )
        # Canonical data is what research reads, so it wins when both exist.
        return self._read(self.folder(found[0], name) / MANIFEST)

    def _read(self, manifest: Path) -> Dataset:
        try:
            return Dataset.model_validate_json(manifest.read_bytes())
        except (OSError, ValidationError) as error:
            raise StoreError(f"{manifest} cannot be read as a dataset.") from error

    def location(self, dataset: Dataset, file: File) -> Path:
        path = Path(file.path)
        return path if path.is_absolute() else self.folder(dataset.kind, dataset.name) / path

    def state(self, dataset: Dataset, version: Version, *, full: bool = False) -> State:
        state: State = "ready"
        for file in version.files:
            path = self.location(dataset, file)
            try:
                found = path.stat()
            except OSError:
                return "missing"
            if found.st_size != file.bytes or (
                fingerprint(path) != file.fingerprint
                if full
                else found.st_mtime_ns != file.mtime_ns
            ):
                state = "changed"
        return state

    def deleted(self, dataset: Dataset, version: Version) -> bool:
        """Whether some files of this version were deleted by the user."""
        return any(
            is_deleted(file) and not self.location(dataset, file).exists() for file in version.files
        )

    def entries(self) -> list[Entry]:
        if not self.database.is_file():
            return []
        with closing(sqlite3.connect(f"file:{self.database}?mode=ro", uri=True)) as connection:
            rows = connection.execute(
                f"SELECT {','.join(Entry._fields)} FROM datasets d WHERE version = "
                "(SELECT max(version) FROM datasets WHERE kind=d.kind AND name=d.name) "
                "ORDER BY name, kind"
            ).fetchall()
        return [Entry(*row) for row in rows]

    def names(self) -> list[tuple[str, str]]:
        """Every dataset there is, from the folders and without the database."""
        return [
            (kind, str(manifest.parent.relative_to(self.root / kind)))
            for kind, manifest in self._manifests()
        ]

    # Writing

    @contextmanager
    def writing(self) -> Generator[None]:
        """Only one writer at a time; others wait their turn."""
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                handle = acquire_file_lock(self.root / ".lock")
                break
            except OwnershipConflictError:
                if time.monotonic() > deadline:
                    raise StoreError("Another `ft data` command is still writing.") from None
                time.sleep(0.05)
        with handle:
            yield

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        self.database.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database, timeout=30, autocommit=True)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            if not connection.execute("PRAGMA user_version").fetchone()[0]:
                connection.executescript("BEGIN;" + SCHEMA.read_text("utf-8") + "COMMIT;")
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        finally:
            connection.close()

    def _index(
        self, connection: sqlite3.Connection, dataset: Dataset, *, full: bool = False
    ) -> None:
        key = (dataset.kind, dataset.name)
        connection.execute("DELETE FROM datasets WHERE kind=? AND name=?", key)
        folder = self.folder(*key)
        for version in dataset.versions:
            files = version.files
            starts = [f.start_time for f in files if f.start_time is not None]
            ends = [f.end_time for f in files if f.end_time is not None]
            counts = [f.rows for f in files]
            connection.execute(
                "INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *key,
                    version.version,
                    dataset.type,
                    dataset.format,
                    dataset.source,
                    json.dumps([market.id for market in dataset.markets]),
                    str(folder),
                    min(starts, default=None),
                    max(ends, default=None),
                    None if None in counts else sum(c for c in counts if c is not None),
                    sum(f.bytes for f in files),
                    self.state(dataset, version, full=full),
                    version.adapter,
                    json.dumps(version.made_from),
                    dataset.terms,
                    version.created_at,
                ),
            )
            connection.executemany(
                "INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        *key,
                        version.version,
                        f.path,
                        f.fingerprint,
                        f.bytes,
                        f.rows,
                        f.start_time,
                        f.end_time,
                    )
                    for f in files
                ],
            )

    def _index_markets(self, connection: sqlite3.Connection) -> None:
        """Markets come from the datasets, the first name winning a disagreement."""
        connection.execute("DELETE FROM markets")
        names = connection.execute(
            "SELECT DISTINCT kind, name FROM datasets ORDER BY kind, name"
        ).fetchall()
        columns = list(Market.model_fields)
        for kind, name in names:
            manifest = self.folder(kind, name) / MANIFEST
            if not manifest.is_file():
                continue
            connection.executemany(
                f"INSERT OR IGNORE INTO markets ({','.join(columns)}) "
                f"VALUES ({','.join('?' * len(columns))})",
                [[getattr(m, c) for c in columns] for m in self._read(manifest).markets],
            )

    def _publish(self, dataset: Dataset) -> None:
        with self._connect() as connection:
            self._index(connection, dataset)
            _step("datasets indexed")
            self._index_markets(connection)

    def add(
        self,
        source: Path,
        *,
        name: str | None = None,
        type: str | None = None,
        origin: str | None = None,
        copy: bool = False,
    ) -> Added:
        """Add a file, a folder of files, or an adapter's folder with a dataset.json."""
        source = source.expanduser().resolve()
        described: Dataset | None = None
        manifest = source / MANIFEST
        if manifest.is_file():
            described = self._read(manifest)
        kind: Kind = described.kind if described else "raw"
        name = name or (described.name if described else None)
        type = type or (described.type if described else None)
        origin = origin or (described.source if described else None)
        if not name or not type or not origin:
            raise StoreError("Say what this is with --name, --type and --source.")
        valid_name(name)
        if not PART.fullmatch(origin):
            raise StoreError("A source is a short lower case word, such as binance.")
        if described:
            latest = described.latest
            if kind == "canonical" and not (latest.adapter and latest.made_from):
                raise StoreError("A canonical dataset.json must say its adapter and made_from.")
            paths = [
                Path(f.path) if Path(f.path).is_absolute() else source / f.path
                for f in latest.files
            ]
        elif source.is_dir():
            paths = sorted(
                p
                for p in source.rglob("*")
                if p.is_file()
                and not any(part.startswith(".") for part in p.relative_to(source).parts)
            )
        else:
            paths = [source]
        if not paths or not all(p.is_file() for p in paths):
            raise StoreError(f"There is no file to add at {source}.")
        if source.is_relative_to(self.root) and source != self.folder(kind, name):
            raise StoreError("That folder already belongs to another dataset.")

        warnings: set[str] = set()
        incoming: list[File] = []
        for index, path in enumerate(paths):
            found = path.stat()
            file = File(
                path=str(path),
                origin=str(path),
                fingerprint=fingerprint(path),
                bytes=found.st_size,
                mtime_ns=found.st_mtime_ns,
            )
            if described:
                said = described.latest.files[index]
                if file.fingerprint != said.fingerprint:
                    raise StoreError(
                        f"{path.name} does not match the fingerprint in its dataset.json."
                    )
                # What a downloader knows about a file and the file cannot say:
                # its dates, and for instance its address and the source's checksum.
                file = File(**{**(said.model_extra or {}), **file.model_dump()})
                file.rows, file.start_time, file.end_time = (
                    said.rows,
                    said.start_time,
                    said.end_time,
                )
            if kind == "canonical":
                checked = check_file(path)
                if (checked.type, checked.source) != (type, origin):
                    raise StoreError(f"{path.name} holds {checked.type} from {checked.source}.")
                file.rows, file.start_time, file.end_time = (
                    checked.rows,
                    checked.start_time,
                    checked.end_time,
                )
                warnings.update(checked.warnings)
            incoming.append(file)

        with self.writing():
            folder = self.folder(kind, name)
            folder.mkdir(parents=True, exist_ok=True)
            manifest, removed = folder / MANIFEST, folder / REMOVED
            restored = False
            if removed.is_file() and not manifest.is_file():
                os.replace(removed, manifest)
                restored = True
            # An adapter may have written straight into our folder.
            own = described is not None and source == folder
            current = self._read(manifest) if manifest.is_file() else None
            if current and (current.type, current.source) != (type, origin):
                raise StoreError(f"{name} already holds {current.type} from {current.source}.")
            _step("folder ready")

            if own and current:
                dataset, changed = current, True
                for version in dataset.versions:
                    for file in version.files:
                        if file.mtime_ns is None:
                            file.mtime_ns = self.location(dataset, file).stat().st_mtime_ns
                _write(manifest, dataset.model_dump_json(indent=2))
            else:
                latest = current.latest if current else None
                kept = list(latest.files) if latest else []
                known = {f.fingerprint for f in kept}
                new: list[File] = []
                for file in incoming:
                    if file.fingerprint not in known:
                        known.add(file.fingerprint)
                        new.append(file)
                changed = bool(new) or restored
                if new:
                    replaced = [old for old in kept if any(_replaces(f, old) for f in new)]
                    # Parts and neighbouring days of one download are not a clash.
                    clashes = [
                        old
                        for old in kept
                        for f in new
                        if _overlaps(f, old) and not (_key(f) and _key(old))
                    ]
                    inside = bool(clashes)
                    if any(old not in replaced for old in clashes):
                        warnings.add("This version holds files whose dates overlap.")
                    if copy:
                        new = [self._copy(folder, file) for file in new]
                    files = [f for f in kept if f not in replaced] + new
                    number = (latest.version + bool(replaced or inside)) if latest else 1
                    version = Version(
                        version=number,
                        created_at=(
                            latest.created_at
                            if latest and number == latest.version
                            else datetime.now(UTC).isoformat(timespec="seconds")
                        ),
                        adapter=described.latest.adapter if described else None,
                        made_from=described.latest.made_from if described else [],
                        files=files,
                    )
                    markets = {m.id: m for m in (current.markets if current else [])}
                    markets |= {m.id: m for m in (described.markets if described else [])}
                    suffix = "".join(paths[0].suffixes[-2:]).lstrip(".") or "unknown"
                    # What is noted about a dataset that exists stays as it is.
                    said_about = current or described
                    dataset = Dataset(
                        **((said_about.model_extra or {}) if said_about else {}),
                        kind=kind,
                        name=name,
                        type=type,
                        format=(
                            f"{type} v{formats()[type].version if type in formats() else 1}"
                            if kind == "canonical"
                            else described.format
                            if described
                            else suffix
                        ),
                        source=origin,
                        terms=(described.terms if described else None)
                        or (current.terms if current else None),
                        markets=list(markets.values()),
                        versions=[
                            v for v in (current.versions if current else []) if v.version != number
                        ]
                        + [version],
                    )
                    _write(manifest, dataset.model_dump_json(indent=2))
                else:
                    assert current is not None
                    dataset = current
            _step("manifest in place")
            self._publish(dataset)
        return Added(dataset, changed, sorted(warnings))

    def _copy(self, folder: Path, file: File) -> File:
        source = Path(file.path)
        target = folder / "files"
        target.mkdir(exist_ok=True)
        stem, suffix = source.name.split(".", 1) if "." in source.name else (source.name, "")
        name = f"{stem}.{file.fingerprint[7:15]}" + (f".{suffix}" if suffix else "")
        temporary = target / f".{name}.tmp"
        shutil.copyfile(source, temporary)
        with temporary.open("rb") as handle:
            os.fsync(handle.fileno())
        if fingerprint(temporary) != file.fingerprint:
            temporary.unlink()
            raise StoreError(f"{source.name} changed while it was copied.")
        _step("file copied")
        os.replace(temporary, target / name)
        _sync_directory(target)
        return file.model_copy(
            update={"path": f"files/{name}", "mtime_ns": (target / name).stat().st_mtime_ns}
        )

    def check(
        self, name: str | None = None, *, full: bool = False
    ) -> list[tuple[str, str, int, State]]:
        """Look at the files again and remember what was found."""
        with self.writing():
            wanted = [(e.kind, e.name) for e in self.entries() if name in (None, e.name)]
            if name and not wanted:
                self.load(name)
            found: list[tuple[str, str, int, State]] = []
            with self._connect() as connection:
                for kind, each in wanted:
                    manifest = self.folder(kind, each) / MANIFEST
                    if not manifest.is_file():
                        connection.execute(
                            "UPDATE datasets SET state='missing' WHERE kind=? AND name=?",
                            (kind, each),
                        )
                        found.append((kind, each, 0, "missing"))
                        continue
                    dataset = self._read(manifest)
                    for version in dataset.versions:
                        state = self.state(dataset, version, full=full)
                        connection.execute(
                            "UPDATE datasets SET state=? WHERE kind=? AND name=? AND version=?",
                            (state, kind, each, version.version),
                        )
                        found.append((kind, each, version.version, state))
                    if full:
                        self._remember_times(dataset)
        return found

    def _remember_times(self, dataset: Dataset) -> None:
        """A file that was only touched is unchanged once its fingerprint is confirmed."""
        moved = False
        for version in dataset.versions:
            for file in version.files:
                path = self.location(dataset, file)
                if path.is_file() and (found := path.stat()).st_mtime_ns != file.mtime_ns:
                    if found.st_size == file.bytes and fingerprint(path) == file.fingerprint:
                        file.mtime_ns, moved = found.st_mtime_ns, True
        if moved:
            _write(
                self.folder(dataset.kind, dataset.name) / MANIFEST,
                dataset.model_dump_json(indent=2),
            )

    def mark(
        self,
        name: str,
        kind: str,
        *,
        keep: bool | None = None,
        project: dict[str, str] | None = None,
    ) -> None:
        """Note in dataset.json that the user keeps it, or that a project uses it."""

        def said(extra: dict[str, Any]) -> None:
            if keep is not None:
                extra["keep"] = keep
            if project:
                others = [p for p in extra.get("projects", []) if p.get("id") != project["id"]]
                extra["projects"] = [*others, project]

        self.note(name, kind, said)

    def note(self, name: str, kind: str, change: Callable[[dict[str, Any]], None]) -> None:
        """Change what dataset.json says besides its files."""
        with self.writing():
            dataset = self.load(name, kind)
            extra = dataset.model_extra
            assert extra is not None
            before = dict(extra)
            change(extra)
            if extra != before:
                _write(self.folder(kind, name) / MANIFEST, dataset.model_dump_json(indent=2))

    def tell(self, name: str, kind: str, found: dict[str, dict[str, Any]]) -> None:
        """Note beside each file what was seen inside it. ``found`` is by fingerprint."""
        with self.writing():
            dataset = self.load(name, kind)
            for version in dataset.versions:
                for file in version.files:
                    if file.fingerprint in found and file.model_extra is not None:
                        file.model_extra["inside"] = found[file.fingerprint]
            _write(self.folder(kind, name) / MANIFEST, dataset.model_dump_json(indent=2))

    def relocate(self, name: str, kind: str, places: dict[str, Path]) -> int:
        """Remember where moved files are now. Nothing is moved or copied.

        ``places`` goes from the path in dataset.json to the new one. A file is only
        accepted when its content is the same; returns how many were.
        """
        checked = {old: (path, path.stat(), fingerprint(path)) for old, path in places.items()}
        with self.writing():
            dataset = self.load(name, kind)
            done: set[str] = set()
            for version in dataset.versions:
                for file in version.files:
                    path, found, content = checked.get(file.path, (None, None, ""))
                    if not path or not found or content != file.fingerprint:
                        continue
                    done.add(file.path)
                    file.path, file.mtime_ns = str(path), found.st_mtime_ns
            if done:
                _write(self.folder(kind, name) / MANIFEST, dataset.model_dump_json(indent=2))
                self._publish(dataset)
        return len(done)

    # Deleting

    def delete(self, name: str, kind: str, inside: Path) -> int:
        """Delete a dataset and its files under ``inside``. Returns the bytes freed.

        A file that another dataset also names, or that lies elsewhere, stays.
        """
        self.load(name, kind)
        whole = Cut("raw" if kind == "raw" else "canonical", name)
        return self.cut([whole], inside=inside).bytes

    def weigh(self, cuts: Sequence[Cut], inside: Path | None = None) -> Weighed:
        """What would be deleted and what stays, without changing anything."""
        found = Weighed()
        used: set[Path] = set()
        digest = hashlib.sha256(repr(sorted(cuts, key=lambda c: (c.kind, c.name))).encode())
        asked = {self.folder(cut.kind, cut.name): cut for cut in cuts}
        for folder, cut in asked.items():
            manifest = folder / MANIFEST
            if not manifest.is_file():
                raise StoreError(f"{cut.name} is no longer on the list.")
            # What was counted inside the files says nothing about what they are, and it
            # is written in the background, also between looking and deleting.
            read = self._read(manifest)
            for version in read.versions:
                for file in version.files:
                    (file.model_extra or {}).pop("inside", None)
            digest.update(read.model_dump_json().encode())
        chosen: list[tuple[Dataset, Version, File, Path]] = []
        # A dataset that was only taken off the list can come back, with its files.
        for folder, dataset in self._everything():
            cut = asked.get(folder)
            for version in dataset.versions:
                for file in version.files:
                    path = self.location(dataset, file)
                    if cut and (cut.files is None or file.path in cut.files):
                        chosen.append((dataset, version, file, path))
                    elif not is_deleted(file):
                        used.add(path.resolve())
        for dataset, version, file, path in chosen:
            real = path.resolve()
            if real in found.files or real in found.stays:
                continue
            try:
                now = path.stat()
            except OSError:
                continue
            if not self._ours(dataset, version, file, path, inside):
                found.stays[real] = "own"
            elif real in used:
                found.stays[real] = "used"
            elif (now.st_size, now.st_mtime_ns) != (file.bytes, file.mtime_ns):
                found.stays[real] = "changed"
            else:
                found.files[real] = (now.st_size, now.st_mtime_ns)
        for folder, cut in asked.items():
            if cut.files is None:
                self._program_list(self._read(folder / MANIFEST), found)
        for path in sorted(found.files):
            digest.update(f"{path} {found.files[path]}".encode())
        digest.update(repr(sorted(found.stays.items())).encode())
        found.token = digest.hexdigest()
        return found

    def _everything(self) -> Iterable[tuple[Path, Dataset]]:
        """Every dataset, and those that were taken off the list."""
        for _, manifest in self._manifests():
            yield manifest.parent, self._read(manifest)
        for kind in KINDS:
            for removed in sorted((self.root / kind).rglob(REMOVED)):
                if not (removed.parent / MANIFEST).is_file():
                    yield removed.parent, self._read(removed)

    def _in_our_folders(self, path: Path, inside: Path | None = None) -> bool:
        """Whether a file really lies where FinThesis puts its own, not through a link."""
        root = self.paths.data_root.resolve()
        real = path.resolve()
        return (
            not path.is_symlink()
            and any(real.is_relative_to(root / name) for name in OURS)
            and (inside is None or real.is_relative_to(inside.resolve()))
        )

    def _ours(
        self, dataset: Dataset, version: Version, file: File, path: Path, inside: Path | None
    ) -> bool:
        """Whether FinThesis downloaded or made this file itself."""
        if not self._in_our_folders(path, inside) or dataset.source == "my-files":
            return False
        by_program = any(
            path.resolve().is_relative_to(self.paths.data_root.resolve() / name)
            for name in OURS
            if name.startswith("adapters")
        )
        made = dataset.kind == "canonical" and bool(version.adapter)
        return made or by_program or bool((file.model_extra or {}).get("url"))

    def _program_list(self, dataset: Dataset, found: Weighed) -> None:
        """The adapters' program keeps a dataset.json beside its files. It goes with
        the last of them, or the program would believe that they are still there."""
        paths = {self.location(dataset, f).resolve() for v in dataset.versions for f in v.files}
        if not paths or any(path in found.stays for path in paths):
            return
        root = self.paths.data_root.resolve()
        for path in paths & found.files.keys():
            if not any(path.is_relative_to(root / n) for n in OURS if n.startswith("adapters")):
                return
            for folder in path.parents:
                beside = folder / MANIFEST
                if folder.parent == root:
                    return
                if beside.is_file() and not beside.is_symlink():
                    said = self._read(beside)
                    if (said.kind, said.name) == (dataset.kind, dataset.name):
                        now = beside.stat()
                        found.files[beside] = (now.st_size, now.st_mtime_ns)
                    return
            return

    def cut(
        self, cuts: Sequence[Cut], *, token: str | None = None, inside: Path | None = None
    ) -> Freed:
        """Delete datasets, or some of their files, and the files nothing else uses.

        First a note of the files is written, then dataset.json, then the database,
        and the files last. After a stop at any point the list works, and what the
        note names and no dataset uses is found by ``leftovers``.
        """
        with self.writing():
            weighed = self.weigh(cuts, inside)
            if token is not None and token != weighed.token:
                raise StoreError("Something changed since you looked. Look again.")
            self._forget_notes()
            note = self.root / DELETING / f"{uuid.uuid4().hex}.json"
            if weighed.files:
                note.parent.mkdir(parents=True, exist_ok=True)
                said = {
                    "datasets": [[cut.kind, cut.name] for cut in cuts],
                    "files": [[str(path), *found] for path, found in weighed.files.items()],
                }
                _write(note, json.dumps(said))
            _step("deletion noted")
            for cut in cuts:
                if cut.files is None:
                    self._unlist(cut, weighed)
                else:
                    self._shorten(cut, cut.files, weighed)
                _step("list changed")
            with self._connect() as connection:
                for cut in cuts:
                    if cut.files is None:
                        connection.execute(
                            "DELETE FROM datasets WHERE kind=? AND name=?", (cut.kind, cut.name)
                        )
                    else:
                        self._index(connection, self.load(cut.name, cut.kind))
                self._index_markets(connection)
            _step("database changed")
            freed = self._erase(weighed.files)
            if not freed.failed:
                note.unlink(missing_ok=True)
        return freed

    def _unlist(self, cut: Cut, weighed: Weighed) -> None:
        folder = self.folder(cut.kind, cut.name)
        dataset = self._read(folder / MANIFEST)
        paths = {self.location(dataset, f).resolve() for v in dataset.versions for f in v.files}
        stays = {weighed.stays.get(path) for path in paths}
        if paths & weighed.files.keys() or "used" in stays or "changed" in stays:
            (folder / MANIFEST).unlink()
        else:
            # Only the user's own files: adding them again brings everything back.
            os.replace(folder / MANIFEST, folder / REMOVED)
        _sync_directory(folder)

    def _shorten(self, cut: Cut, files: frozenset[str], weighed: Weighed) -> None:
        """A new version without these files. Older ones say which of theirs are gone."""
        dataset = self.load(cut.name, cut.kind)
        latest = dataset.latest
        left = [f.model_copy(deep=True) for f in latest.files if f.path not in files]
        if not left or len(left) == len(latest.files):
            raise StoreError("Something changed since you looked. Look again.")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        for version in dataset.versions:
            for file in version.files:
                if (
                    file.path in files
                    and self.location(dataset, file).resolve() in weighed.files
                    and file.model_extra is not None
                ):
                    file.model_extra["deleted"] = now[:10]
        dataset.versions.append(
            Version(
                version=latest.version + 1,
                created_at=now,
                adapter=latest.adapter,
                made_from=latest.made_from,
                files=left,
            )
        )
        if dataset.model_extra is not None:
            dataset.model_extra["deleted"] = list(cut.deleted)
        _write(self.folder(cut.kind, cut.name) / MANIFEST, dataset.model_dump_json(indent=2))

    def _erase(self, files: dict[Path, tuple[int, int]]) -> Freed:
        """Delete files that are still exactly the ones that were looked at."""
        freed, failed = 0, list[Path]()
        for path, (size, moment) in files.items():
            try:
                now = path.lstat()
                if (now.st_size, now.st_mtime_ns) != (size, moment):
                    continue
                path.unlink()
                freed += size
            except FileNotFoundError:
                continue
            except OSError:
                failed.append(path)
            _step("file deleted")
        return Freed(freed, failed)

    def _notes(self) -> list[Path]:
        return sorted((self.root / DELETING).glob("*.json"))

    def _left(self, notes: Iterable[Path]) -> dict[Path, tuple[int, int]]:
        """Files of deletions that stopped halfway, which nothing uses."""
        noted: dict[Path, tuple[int, int]] = {}
        for note in notes:
            try:
                for path, size, moment in json.loads(note.read_bytes())["files"]:
                    noted[Path(path)] = (int(size), int(moment))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if not noted:
            return {}
        used = {
            self.location(dataset, file).resolve()
            for _, dataset in self._everything()
            for version in dataset.versions
            for file in version.files
            if not is_deleted(file)
        }
        found: dict[Path, tuple[int, int]] = {}
        for path, was in noted.items():
            try:
                now = path.lstat()
            except OSError:
                continue
            if (
                path not in used
                and (now.st_size, now.st_mtime_ns) == was
                and self._in_our_folders(path)
            ):
                found[path] = was
        return found

    def leftovers(self) -> dict[Path, int]:
        """Files that a stopped deletion left, with their sizes. Nothing is deleted."""
        notes = self._notes()
        if not notes:
            return {}
        try:
            handle = acquire_file_lock(self.root / ".lock")
        except OwnershipConflictError:
            return {}  # Somebody is writing; perhaps that very deletion.
        with handle:
            return {path: size for path, (size, _) in self._left(notes).items()}

    def clear_leftovers(self) -> Freed:
        """Delete what a stopped deletion left, and finish what it did not."""
        with self.writing():
            notes = self._notes()
            behind: set[tuple[str, str]] = set()
            for note in notes:
                try:
                    behind |= {(k, n) for k, n in json.loads(note.read_bytes())["datasets"]}
                except (OSError, ValueError, KeyError, TypeError):
                    continue
            freed = self._erase(self._left(notes))
            self._forget_notes()
            # The stop may have come before the database heard of it.
            with self._connect() as connection:
                for kind, name in sorted(behind):
                    if (self.folder(kind, name) / MANIFEST).is_file():
                        self._index(connection, self.load(name, kind))
                    else:
                        connection.execute(
                            "DELETE FROM datasets WHERE kind=? AND name=?", (kind, name)
                        )
                self._index_markets(connection)
        return freed

    def _forget_notes(self) -> None:
        """Remove the notes that have nothing more to say, and half-written ones."""
        for partial in (self.root / DELETING).glob(".*.tmp"):
            partial.unlink(missing_ok=True)
        for note in self._notes():
            if not self._left([note]):
                note.unlink(missing_ok=True)

    def remove(self, name: str, kind: str | None = None) -> Kind:
        """Take a dataset out of the list. Its files stay where they are."""
        with self.writing():
            kinds = [
                k
                for k in ((kind,) if kind else KINDS)
                if (self.folder(k, name) / MANIFEST).is_file()
            ]
            if len(kinds) > 1:
                raise StoreError(f"{name} exists as raw and canonical. Say --kind.")
            dataset = self.load(name, kind)
            folder = self.folder(dataset.kind, name)
            os.replace(folder / MANIFEST, folder / REMOVED)
            _sync_directory(folder)
            _step("manifest renamed")
            with self._connect() as connection:
                connection.execute(
                    "DELETE FROM datasets WHERE kind=? AND name=?", (dataset.kind, name)
                )
                self._index_markets(connection)
        return dataset.kind

    def rebuild(self) -> int:
        """Make the database again from every dataset.json."""
        with self.writing():
            with self._connect() as connection:
                connection.execute("DELETE FROM datasets")
                count = 0
                for kind, manifest in self._manifests():
                    dataset = self._read(manifest)
                    if (dataset.kind, self.folder(kind, dataset.name)) != (kind, manifest.parent):
                        raise StoreError(f"{manifest} does not belong in that folder.")
                    self._index(connection, dataset)
                    count += 1
                self._index_markets(connection)
        return count

    def _manifests(self) -> Iterable[tuple[Kind, Path]]:
        for kind in KINDS:
            for manifest in sorted((self.root / kind).rglob(MANIFEST)):
                # A dataset's own copied files are never datasets themselves.
                if "files" not in manifest.relative_to(self.root).parts:
                    yield kind, manifest
