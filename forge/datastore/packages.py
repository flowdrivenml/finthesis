"""Look into a package without unpacking it to the disk.

A package can be broken, or made to harm: names that point outside, a small file that
grows without end, packages inside packages. So nothing is ever written, only the
names' last part is shown, and size, number and depth have limits.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import struct
import tarfile
import zipfile
import zlib
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import IO, Any

from pydantic import BaseModel

from forge.instruments.values import array, obj

# Names shown, files looked at, and packages inside packages.
SHOWN = 5
MOST = 10_000
DEPTH = 2
# The largest inner package or answer held in memory.
HELD = 256 * 1024**2
ANSWER = 64 * 1024**2
# Past this a package that grew more than GROWTH times is not honest data.
FREE = 1024**3
GROWTH = 500
LARGEST = 500 * 1024**3
CHUNK = 1024**2
_LINE = 4000
_GAPS = 20
_TEXT = re.compile(r"\.(csv|tsv|jsonl|ndjson|txt|data|log)$")
BROKEN = (
    OSError,
    ValueError,
    EOFError,
    RuntimeError,
    NotImplementedError,
    ImportError,
    IndexError,
    KeyError,
    TypeError,
    zlib.error,
    struct.error,
    zipfile.BadZipFile,
    tarfile.TarError,
)


class PackageError(ValueError):
    """The package cannot be read, in words for a person."""


class Listed(BaseModel):
    """What one package says about itself."""

    names: list[str] = []
    files: int = 0
    # None when the package does not say.
    opened: int | None = None
    problem: str = ""


class Gap(BaseModel):
    # Nanoseconds since 1970: the first and the last row that is not there.
    first: int
    last: int


class Counted(BaseModel):
    """What was found by reading a whole file once."""

    # As the file was then: another size or time means that it must be read again.
    bytes: int
    mtime_ns: int
    rows: int | None = None
    opened: int | None = None
    names: list[str] = []
    files: int = 0
    # Rows that must be there and are not. None when that was not looked at.
    missing: int | None = None
    gaps: list[Gap] = []
    problem: str = ""


class Stopped(Exception):
    """The person stopped it."""


def plain(name: str) -> str:
    """The last part of a name, without anything a screen could trip over."""
    last = re.split(r"[/\\]", name.rstrip("/\\"))[-1]
    return "".join(c if c.isprintable() else "?" for c in last)[:160] or "?"


def why(error: BaseException) -> str:
    if isinstance(error, PackageError):
        return str(error)
    if isinstance(error, FileNotFoundError):
        return "The file was not found."
    if isinstance(error, RuntimeError) and "password" in str(error):
        return "It has a password."
    return "It cannot be opened. It may be broken."


def _ending(name: str) -> str:
    name = name.lower()
    for ending in (".tar.gz", ".tgz", ".zip", ".gz", ".lz4", ".xlsx", ".parquet", ".tar"):
        if name.endswith(ending):
            return ".tar.gz" if ending == ".tgz" else ending
    return ""


def listing(path: Path) -> Listed:
    """Names and opened size from the table of contents alone. Reads almost nothing."""
    try:
        ending = _ending(path.name)
        if ending == ".zip":
            with zipfile.ZipFile(path) as archive:
                inner = [i for i in archive.infolist() if not i.is_dir()]
            if len(inner) > MOST:
                raise PackageError(f"It holds more than {MOST:,} files.")
            return Listed(
                names=[plain(i.filename) for i in inner[:SHOWN]],
                files=len(inner),
                opened=sum(i.file_size for i in inner),
                problem="" if inner else "It is empty.",
            )
        if ending == ".parquet":
            parquet: Any = import_module("pyarrow.parquet").read_metadata(path)
            groups = range(parquet.num_row_groups)
            return Listed(opened=sum(parquet.row_group(n).total_byte_size for n in groups), files=1)
        if ending in (".gz", ".lz4"):
            path.stat()
            # The size at the end of a GZ is only right below 4 GB, so it is counted instead.
            return Listed(names=[plain(path.name[: -len(ending)])], files=1)
        if ending == ".tar.gz":
            path.stat()
            return Listed()
        return Listed(files=1, opened=path.stat().st_size)
    except BROKEN as error:
        return Listed(problem=why(error))


class _Watched(io.RawIOBase):
    """Counts what comes out of a package, and stops when it is too much or not wanted."""

    def __init__(self, handle: IO[bytes], watch: _Watch) -> None:
        self.handle, self.watch = handle, watch

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        content = self.handle.read(len(buffer))
        self.watch.saw(len(content))
        buffer[: len(content)] = content
        return len(content)


class _Watch:
    def __init__(self, packed: int, stopped: Callable[[], bool]) -> None:
        self.packed, self.stopped = max(1, packed), stopped
        self.opened = 0

    def saw(self, size: int) -> None:
        if self.stopped():
            raise Stopped
        self.opened += size
        if self.opened > LARGEST or (self.opened > FREE and self.opened > GROWTH * self.packed):
            raise PackageError("It grows far too much when it is opened, so we stopped.")


def _held(handle: IO[bytes], most: int) -> io.BytesIO:
    content = handle.read(most + 1)
    if len(content) > most:
        raise PackageError("A package inside it is too large to look into.")
    return io.BytesIO(content)


def _members(
    handle: IO[bytes], name: str, watch: _Watch, depth: int = 0
) -> Iterator[tuple[str, IO[bytes]]]:
    """Every file in a package, also in a package inside it, one at a time."""
    ending = _ending(name)
    if ending and ending not in (".parquet", ".xlsx") and depth >= DEPTH:
        raise PackageError("It holds packages inside packages inside packages.")
    if ending == ".zip":
        with zipfile.ZipFile(handle) as archive:
            inner = [i for i in archive.infolist() if not i.is_dir()]
            if len(inner) > MOST:
                raise PackageError(f"It holds more than {MOST:,} files.")
            for item in inner:
                with archive.open(item) as file:
                    # The bytes inside an inner package are counted once they come out of it.
                    nested = _ending(item.filename) in (".zip", ".xlsx", ".gz", ".tar.gz")
                    yield from _members(
                        _held(file, HELD) if nested else file, item.filename, watch, depth + 1
                    )
    elif ending in (".tar.gz", ".tar"):
        # Also what lies between its files is watched, so it is unpacked in two steps.
        raw = gzip.open(handle) if ending == ".tar.gz" else handle
        between = _Watched(raw, _Watch(watch.packed, watch.stopped))  # pyright: ignore[reportArgumentType]
        with tarfile.open(fileobj=between, mode="r|") as tar:
            for number, member in enumerate(tar):
                if number >= MOST:
                    raise PackageError(f"It holds more than {MOST:,} files.")
                if member.isfile() and (file := tar.extractfile(member)):
                    yield from _members(file, member.name, watch, depth + 1)
        while between.read(CHUNK):  # To the end, where the check of the content is.
            pass
    elif ending == ".gz":
        with gzip.open(handle) as file:
            yield from _members(file, name[:-3], watch, depth + 1)  # pyright: ignore[reportArgumentType]
    elif ending == ".lz4":
        pyarrow: Any = import_module("pyarrow")
        with pyarrow.input_stream(handle, compression="lz4") as file:
            yield from _members(file, name[:-4], watch, depth + 1)
    elif ending == ".xlsx":
        with zipfile.ZipFile(handle) as book, book.open("xl/worksheets/sheet1.xml") as sheet:
            yield name, io.BufferedReader(_Watched(sheet, watch), CHUNK)
    else:
        yield name, io.BufferedReader(_Watched(handle, watch), CHUNK)


@contextmanager
def _opened(
    path: Path, stopped: Callable[[], bool] = lambda: False
) -> Generator[tuple[_Watch, Iterator[tuple[str, IO[bytes]]]]]:
    with path.open("rb") as handle:
        watch = _Watch(path.stat().st_size, stopped)
        yield watch, _members(handle, path.name, watch)


# Counting


def _moment(text: str) -> int:
    """A time as a source writes it, in seconds, milliseconds, microseconds or words."""
    try:
        number = float(text)
    except ValueError:
        said = datetime.fromisoformat(text)
        return int((said if said.tzinfo else said.replace(tzinfo=UTC)).timestamp()) * 10**9
    scale = 10**9 if number < 1e11 else 10**6 if number < 1e14 else 1000 if number < 1e17 else 1
    return int(number) * scale if number >= 1e11 else int(number * scale)


def _headed(first: bytes) -> bool:
    return not re.match(rb'\s*"?-?[0-9.]', first)


class _Times:
    """Collects the time of every row of a table."""

    def __init__(self, name: str, names: list[str]) -> None:
        self.name, self.names = name, names
        self.found: set[int] = set()
        self.rows = 0
        # A file without the column we know: then nothing is said about gaps.
        self.lost = False

    def taken(self) -> int:
        rows, self.rows = self.rows, 0
        return rows

    def read(self, first: bytes, file: IO[bytes]) -> None:
        headed = _headed(first)
        place = _place(first, self.name, self.names)
        for line in (first, *iter(lambda: file.readline(_LINE), b"")):
            if line.strip() and not (headed and line is first):
                self.rows += 1
                self.found.add(_moment(line.split(b",")[place].decode().strip().strip('"')))


def _place(first: bytes, name: str, names: list[str]) -> int:
    """Where the time column is, or -1."""
    heads = [h.strip().strip('"') for h in first.decode("utf-8", "replace").split(",")]
    heads = heads if _headed(first) else names
    return heads.index(name) if name in heads else -1


def _csv(file: IO[bytes], times: _Times | None) -> int:
    first = file.readline(_LINE)
    if times and first.strip():
        if _place(first, times.name, times.names) >= 0:
            times.read(first, file)
            return times.taken()
        times.lost = True
    rows = _lines(file, first, quotes=True)
    return max(0, rows - (1 if first.strip() and _headed(first) else 0))


def _lines(file: IO[bytes], first: bytes = b"", *, quotes: bool = False) -> int:
    """How many lines hold something, with what was already read of the first one.

    In a table, a line break inside quotes does not start a new row.
    """
    rows, last, inside = 0, b"\n", False
    chunk = first or file.read(CHUNK)
    while chunk:
        told, ended = chunk, chunk[-1:]
        if quotes and (inside or b'"' in chunk):
            pieces = chunk.split(b'"')
            told = b'"'.join(pieces[inside::2])
            inside = inside == (len(pieces) % 2 == 1)
            ended = b'"' if inside else told[-1:]
        rows += told.count(b"\n")
        # Empty lines, as at the end of some files, are no rows.
        if b"\n\n" in (both := last + told):
            rows -= len(re.findall(rb"\n(?=\n)", both))
        last = ended
        chunk = file.read(CHUNK)
    return rows + (last != b"\n")


def _answers(answer: dict[str, object]) -> list[dict[str, object]] | None:
    """The rows in one saved answer of Alpaca, Massive, Kalshi or Kraken."""
    if "bars" in answer:
        return [
            obj(bar) for some in obj(answer["bars"] or {}).values() for bar in array(some or [])
        ]
    for key in ("results", "candlesticks", "trades"):
        if key in answer:
            return [obj(row) for row in array(answer[key] or [])]
    if "result" in answer:
        heads = ["price", "volume", "timestamp", "type", "order_type", "misc", "trade_id"]
        return [
            dict(zip(heads, array(row), strict=False))
            for key, some in obj(answer["result"] or {}).items()
            if key != "last"
            for row in array(some)
        ]
    # What a market is, without any rows of its own.
    return [] if "market" in answer else None


def _json(file: IO[bytes]) -> int | None:
    found = _answers(obj(json.loads(_held(file, ANSWER).getvalue())))
    return None if found is None else len(found)


def _jsonl(file: IO[bytes]) -> int:
    first = file.readline(200)
    if b'"result"' not in first:
        return _lines(file, first)
    rows = 0
    rest = first + (b"" if first.endswith(b"\n") else file.readline())
    while rest:
        rows += len(_answers(obj(json.loads(rest))) or [])
        rest = file.readline()
    return rows


def _sheet(file: IO[bytes]) -> int:
    rows, kept = 0, b""
    while chunk := file.read(CHUNK):
        both = kept + chunk
        rows += both.count(b"<row ") + both.count(b"<row>")
        kept = both[-4:]
    # The first row holds the names.
    return max(0, rows - 1)


def _gaps(times: set[int], start: int, end: int, step: int) -> tuple[int, list[Gap]]:
    """The rows that must be between two moments, both included, and are not."""
    size = step * 10**9
    missing, gaps = 0, list[Gap]()
    for moment in range(start + (-start % size), end + 1, size):
        if moment in times:
            continue
        missing += 1
        if gaps and gaps[-1].last == moment - size:
            gaps[-1].last = moment
        elif len(gaps) < _GAPS:
            gaps.append(Gap(first=moment, last=moment))
    return missing, gaps


def count(
    path: Path,
    *,
    stopped: Callable[[], bool] = lambda: False,
    time: str = "",
    names: list[str] | None = None,
    step: int | None = None,
    span: tuple[int, int] | None = None,
) -> Counted:
    """Read a file to its end: how many rows, how large, and whether it opens at all.

    ``time`` is the time column, ``names`` the columns when the file has no heading row,
    and ``step`` the seconds between two rows, when every row in ``span`` must be there.
    """
    before = path.stat()
    found = Counted(bytes=before.st_size, mtime_ns=before.st_mtime_ns)
    times = _Times(time, names or []) if time and step and span else None
    try:
        if _ending(path.name) == ".parquet":
            metadata: Any = import_module("pyarrow.parquet").read_metadata(path)
            groups = range(metadata.num_row_groups)
            found.rows, found.files = int(metadata.num_rows), 1
            found.opened = sum(int(metadata.row_group(n).total_byte_size) for n in groups)
            return found
        with _opened(path, stopped) as (watch, members):
            rows: int | None = 0
            for name, file in members:
                found.files += 1
                if len(found.names) < SHOWN:
                    found.names.append(plain(name))
                some = _rows_of(name.lower(), file, times)
                rows = None if rows is None or some is None else rows + some
                # To its end, so that the package's own check of its content is made.
                while file.read(CHUNK):
                    pass
            found.opened = watch.opened
            if not found.files:
                raise PackageError("It is empty.")
        if times and step and span and not times.lost:
            found.missing, found.gaps = _gaps(times.found, *span, step)
        found.rows = rows
    except Stopped:
        raise
    except BROKEN as error:
        found.problem, found.rows, found.missing, found.gaps = why(error), None, None, []
    return found


def _rows_of(name: str, file: IO[bytes], times: _Times | None) -> int | None:
    if name.endswith((".csv", ".tsv")):
        return _csv(file, times)
    if name.endswith(".xlsx"):
        return _sheet(file)
    if name.endswith((".jsonl", ".ndjson")):
        return _jsonl(file)
    if name.endswith(".json"):
        return _json(file)
    if name.endswith((".data", ".txt", ".log")) or "." not in name:
        return _lines(file)
    return None


# The first rows


type Table = tuple[list[tuple[str, str]], list[list[str]]]


def _cut(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value) if value is not None else ""
    return text if len(text) <= 200 else text[:199] + "…"


def _flat(message: dict[str, object]) -> dict[str, object]:
    """One level of names inside names, as ``data.b``."""
    found: dict[str, object] = {}
    for key, value in message.items():
        if inner := obj(value):
            found |= {f"{key}.{name}": each for name, each in inner.items()}
        else:
            found[key] = value
    return found


def _table(rows: list[dict[str, object]]) -> Table:
    heads = list(dict.fromkeys(key for row in rows for key in row))
    return [(head, "text") for head in heads], [[_cut(row.get(h)) for h in heads] for row in rows]


def _first_lines(file: IO[bytes], name: str, names: list[str], wanted: int) -> Table:
    # A whole book is one long line. It is cut, and then shown as it is.
    long = 4 * CHUNK if not name.endswith((".csv", ".tsv")) else _LINE
    raw = [file.readline(long).decode("utf-8", "replace") for _ in range(wanted + 1)]
    lines = [line.rstrip("\r\n") for line in raw if line.strip()]
    if not lines:
        return [], []
    if lines[0].startswith("{"):
        try:
            messages = [obj(json.loads(line)) for line in lines[:wanted]]
            if (rows := _answers(messages[0])) and "result" in messages[0]:
                return _table(rows[:wanted])
            return _table([_flat(message) for message in messages])
        except ValueError:
            pass
    if not name.endswith((".csv", ".tsv")):
        return [("line", "text")], [[_cut(line)] for line in lines[:wanted]]
    rows = list(csv.reader(lines, delimiter="\t" if name.endswith(".tsv") else ","))
    if _headed(lines[0].encode()):
        heads, rows = rows[0], rows[1:]
    else:
        # Without a heading row the names come from the source's documentation.
        wide = len(rows[0])
        heads = names if len(names) == wide else [f"column {n + 1}" for n in range(wide)]
    whole = [[_cut(v) for v in (row + [""] * len(heads))[: len(heads)]] for row in rows[:wanted]]
    return [(head, "text") for head in heads], whole


def _first_sheet(file: IO[bytes], wanted: int) -> Table:
    space = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    # Never more than the beginning, however long a cell is.
    trees: Any = import_module("xml.etree.ElementTree")
    pull = trees.XMLPullParser(["end"])
    rows: list[list[str]] = []
    for _ in range(32):
        chunk = file.read(CHUNK)
        if not chunk:
            break
        pull.feed(chunk)
        for _, element in pull.read_events():
            if element.tag == space + "row":
                cells = element.findall(space + "c")
                rows.append([_cut("".join(cell.itertext())) for cell in cells])
                element.clear()
        if len(rows) > wanted:
            break
    if not rows:
        return [], []
    heads = rows[0]
    return [(head, "text") for head in heads], [
        (row + [""] * len(heads))[: len(heads)] for row in rows[1 : wanted + 1]
    ]


def parquet_rows(path: Path, wanted: int) -> Table:
    """The columns and first rows of one Parquet file, reading no more than that."""
    file: Any = import_module("pyarrow.parquet").ParquetFile(path)
    with file:
        columns = [(str(f.name), str(f.type)) for f in file.schema_arrow]
        batch = next(file.iter_batches(batch_size=wanted), None)
        if batch is None:
            return columns, []
        # Times stay numbers of nanoseconds, which Python dates cannot hold.
        pa: Any = import_module("pyarrow")
        values = [
            (
                c.cast(pa.timestamp("ns", tz=c.type.tz)).cast(pa.int64())
                if pa.types.is_timestamp(c.type)
                else c
            ).to_pylist()
            for c in batch.columns
        ]
    return columns, [
        ["" if v is None else str(v) for v in row] for row in zip(*values, strict=True)
    ]


def first_rows(path: Path, names: list[str], wanted: int) -> Table:
    """The first rows of an original, also inside a package."""
    if _ending(path.name) == ".parquet":
        return parquet_rows(path, wanted)
    with _opened(path) as (_, members):
        for name, file in members:
            name = name.lower()
            if name.endswith(".xlsx"):
                return _first_sheet(file, wanted)
            if name.endswith(".json"):
                rows = _answers(obj(json.loads(_held(file, ANSWER).getvalue())))
                return _table([_flat(row) for row in (rows or [])[:wanted]])
            if _TEXT.search(name) or "." not in name:
                return _first_lines(file, name, names, wanted)
            return [], []
    return [], []
