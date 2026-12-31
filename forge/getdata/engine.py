"""Find, fetch and keep original files. The finding and the transfer are the
historical downloader's; nothing here touches its registry or workflow.

Files are stored as the source gave them, never changed and never written over.
"""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx

from forge.archives.config import AcquisitionInterval
from forge.archives.files import ArchiveFileError, fingerprint, publish
from forge.archives.models import DiscoveredArchive
from forge.archives.sources.base import DiscoveryError
from forge.archives.sources.exchanges import RATE_CAPS, ExchangeSource
from forge.archives.transfer import download_filename, transfer
from forge.datastore import coverage
from forge.datastore.store import MANIFEST, Store
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client

from .files import find
from .targets import ALL_NAMES, NAMES, DataTarget, SourceTarget

FOLDER = "downloads"
BIG = 5 * 1000**3
KEEP_FREE = 10 * 1000**3


class Stopped(Exception):
    """The person pressed Stop."""


class TooBig(Exception):
    """Ask before going on."""

    def __init__(self, size: int, free: int) -> None:
        super().__init__(size, free)
        self.size, self.free = size, free


@dataclass
class Progress:
    files: int = 0
    done: int = 0
    bytes: int = 0
    days: int = 0
    days_wanted: int = 0
    message: str = ""
    dataset: str = ""
    failed: list[str] = field(default_factory=list[str])


def moment(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def nanoseconds(value: datetime) -> int:
    return int(value.timestamp()) * 1_000_000_000


def covered(spans: list[tuple[int, int]], first: date, last: date) -> list[date]:
    """The whole UTC days that the spans, each with an inclusive end, fill."""
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    days: list[date] = []
    day = first
    while day <= last:
        start = nanoseconds(moment(day))
        end = nanoseconds(moment(day + timedelta(days=1))) - 1
        if any(a <= start and end <= b for a, b in merged):
            days.append(day)
        day += timedelta(days=1)
    return days


def said(days: list[date]) -> str:
    """``2, 3 and 4 Nov``; a long list keeps its ends."""
    if len(days) > 6:
        return f"{len(days)} days between {days[0]:%-d %b %Y} and {days[-1]:%-d %b %Y}"
    words = [f"{day:%-d %b}" for day in days]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def address(url: str) -> str:
    """Where a file came from, without the temporary signature some sources add."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def held_files(data: Store, name: str) -> list[dict[str, object]]:
    """The files of the latest version of one raw dataset that are still there."""
    if not (data.folder("raw", name) / MANIFEST).is_file():
        return []
    dataset = data.load(name, "raw")
    held: list[dict[str, object]] = []
    for file in dataset.latest.files:
        path = data.location(dataset, file)
        if path.is_file() and path.stat().st_size == file.bytes:
            held.append({**file.model_dump(), "path": str(path)})
    return held


def remember_nothing(
    data: Store, name: str, days: list[date], today: date, *, late: int = 7
) -> None:
    """Note the days the source has nothing for, with the day it was asked.

    A file can still appear some days after its day, so the newest ones, within
    ``late`` days, are not noted.
    """
    settled = [day.toordinal() for day in days if day <= today - timedelta(days=late)]
    if not settled or not (data.folder("raw", name) / MANIFEST).is_file():
        return

    def change(extra: dict[str, object]) -> None:
        dataset = data.load(name, "raw")
        extra["nothing"] = coverage.note(
            coverage.noted(dataset, "nothing"), [(day, day) for day in settled], asked=str(today)
        )

    data.note(name, "raw", change)


def _span(item: DiscoveredArchive) -> tuple[int, int]:
    return nanoseconds(item.interval.start), nanoseconds(item.interval.end) - 1


def days_between(first: date, last: date, only: list[tuple[date, date]] | None) -> list[date]:
    every = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    return [day for day in every if only is None or any(a <= day <= b for a, b in only)]


def _wanted(item: DiscoveredArchive, only: list[tuple[date, date]]) -> bool:
    start, end = _span(item)
    return any(
        start < nanoseconds(moment(b + timedelta(days=1))) and end >= nanoseconds(moment(a))
        for a, b in only
    )


def _current(item: DiscoveredArchive, held: list[dict[str, object]]) -> bool:
    """Whether this file is here already, as the source has it now."""
    return any(
        file.get("key") == item.filename
        and (item.source_etag is None or file.get("source_etag") in (None, item.source_etag))
        for file in held
    )


def _monthly(target: DataTarget, kind: str) -> bool:
    """Whole months are published after the month ends."""
    return target.source == "gateio" or kind == "funding"


def _back(target: DataTarget, kind: str) -> int:
    """How many days before the last one the newest complete day is looked for."""
    return 62 if _monthly(target, kind) else 6


async def run(
    target: DataTarget,
    kind: str,
    first: date,
    last: date,
    data: Store,
    data_root: Path,
    progress: Progress,
    *,
    one_day: bool = False,
    confirmed: bool = False,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stopped: Callable[[], bool] = lambda: False,
    today: date | None = None,
    folder: str = FOLDER,
    keep: bool = True,
    only: list[tuple[date, date]] | None = None,
    also: float = 0,
    ask: bool = False,
) -> None:
    """Get the missing files of one instrument from one source.

    ``only`` are the days to get, both ends included, when they are not all of
    the days from ``first`` to ``last``. ``also`` is the room something made from the
    files needs, as a part of their size. With it, or ``ask``, the size is always
    said first.
    """
    settings = settings or HttpSettings()
    name = target.dataset(kind)
    progress.dataset = name
    label = NAMES[target.source]
    # A day is offered only once it is over.
    today = today or datetime.now(UTC).date()
    last = min(last, today - timedelta(days=1))
    if last < first:
        raise FinThesisError("Choose days that are already over.")
    if one_day:
        first = max(first, last - timedelta(days=_back(target, kind)))
    interval = AcquisitionInterval(start=moment(first), end=moment(last + timedelta(days=1)))
    held = held_files(data, name)

    def check() -> None:
        if stopped():
            raise Stopped

    cap = RATE_CAPS.get(target.source, 2.0)
    async with open_configured_http_client(
        settings,
        requests_per_second=min(settings.requests_per_second, cap),
        transport=transport,
    ) as http:
        source = ExchangeSource(target.source, http)
        found: list[DiscoveredArchive] = []
        progress.message = "Looking for files"
        async for item in find(source, target, kind, interval):
            check()
            if only is None or _wanted(item, only):
                found.append(item)
        spans = [_span(item) for item in found]
        spans += [
            (int(str(f["start_time"])), int(str(f["end_time"])))
            for f in held
            if f.get("start_time") is not None and f.get("end_time") is not None
        ]
        have = covered(spans, first, last)
        if one_day:
            if not have:
                raise FinThesisError(
                    f"{label} has no complete day in the last week of these dates."
                )
            first = last = have[-1]
            have = [first]
            found = [item for item in found if _wanted(item, [(first, last)])]
        wanted = days_between(first, last, only)
        have = [day for day in have if day in set(wanted)]
        progress.days, progress.days_wanted = len(have), len(wanted)
        missing = [day for day in wanted if day not in have]
        needed = [item for item in found if not _current(item, held)]
        late = 45 if _monthly(target, kind) else 7
        if not found:
            remember_nothing(data, name, missing, today, late=late)
            raise FinThesisError(f"{label} has no files for these days.")
        progress.files = len(needed)
        partly = [
            day
            for day in missing
            if any(
                a < nanoseconds(moment(day + timedelta(days=1))) and b >= nanoseconds(moment(day))
                for a, b in spans
            )
        ]
        absent = [day for day in missing if day not in partly]
        notes: list[str] = []
        if absent:
            does = "does" if len(absent) == 1 else "do"
            notes.append(f"{said(absent)} {does} not exist at {label}.")
        if partly:
            is_are = "is" if len(partly) == 1 else "are"
            notes.append(
                f"{said(partly)} {is_are} only partly there: {label} has not published the rest."
            )
        if not needed:
            remember_nothing(data, name, absent, today, late=late)
            progress.message = " ".join(["You already have this.", *notes])
            return
        if not confirmed:
            # An order book without a stated size can be very large.
            long = kind == "order-book" and len(wanted) > 7
            await _size_check(
                http, needed, data_root, ask_when_unknown=long, always=ask or also > 0
            )

        into = data_root / folder / name
        into.mkdir(parents=True, exist_ok=True)
        added: list[dict[str, object]] = []
        try:
            for item in needed:
                check()
                progress.message = item.filename
                try:
                    added.append(await _fetch(http, item, into, held, progress, check))
                    progress.done += 1
                except (httpx.HTTPError, ArchiveFileError, OSError) as error:
                    progress.failed.append(f"{item.filename}: {why(error)}")
        finally:
            # What arrived complete is kept, also after Stop.
            if added:
                add_raw(data, data_root / folder, target, kind, name, added, keep)
        remember_nothing(data, name, absent, today, late=late)
        if progress.failed:
            raise FinThesisError(
                f"{len(progress.failed)} of {len(needed)} files did not arrive. "
                + progress.failed[0]
            )
        monthly = any(
            item.interval.end - item.interval.start > timedelta(days=2) for item in needed
        )
        if monthly:
            notes.append(f"{label} gives whole months, so more days came with it.")
        progress.message = " ".join([f"{len(have)} of {len(wanted)} days.", *notes])


def why(error: Exception) -> str:
    """Never the address: it can carry a temporary signature."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    if isinstance(error, httpx.HTTPError):
        return "the connection failed"
    if isinstance(error, OSError):
        return f"the file could not be saved ({error.strerror or type(error).__name__})"
    return str(error)


async def _size_check(
    http: HttpClient,
    needed: list[DiscoveredArchive],
    data_root: Path,
    *,
    ask_when_unknown: bool,
    always: bool,
) -> None:
    """Ask first when it is large, or when the disk would be nearly full."""
    size, _ = await _sizes(http, needed)
    if size is None and not ask_when_unknown and not always:
        return
    data_root.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - a thread of its own
    free = shutil.disk_usage(data_root).free
    if size is None or always or size > BIG or free - size < KEEP_FREE:
        raise TooBig(size or 0, free)


async def _sizes(http: HttpClient, needed: list[DiscoveredArchive]) -> tuple[int | None, bool]:
    """Judge the size from a few files, and say whether it is exact. A source may not say."""
    sizes: list[int] = []
    for item in needed[:: max(1, len(needed) // 5)][:5]:
        try:
            response = await http.head(str(item.download_url))
        except httpx.HTTPError:
            continue
        length = response.headers.get("content-length", "")
        if length.isdigit():
            sizes.append(int(length))
    if len(sizes) == len(needed):
        return sum(sizes), True
    return (sum(sizes) // len(sizes) * len(needed) if sizes else None), False


@dataclass(frozen=True)
class Newer:
    """What a source has for some days, before anything is downloaded."""

    days: list[date]
    bytes: int | None
    # False when the size was judged from a few files.
    exact: bool = True
    files: int = 0
    # What else the person should know before starting.
    said: str = ""


async def look(
    target: DataTarget,
    kind: str,
    first: date,
    last: date,
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    stopped: Callable[[], bool] = lambda: False,
    held: list[dict[str, object]] | None = None,
    only: list[tuple[date, date]] | None = None,
    one_day: bool = False,
) -> Newer:
    """Ask which of these days the source has. Nothing is downloaded or saved.

    With the files that are here, ``held``, the size is that of the others alone, as
    ``run`` would fetch them; ``only`` and ``one_day`` mean what they mean there.
    """
    if last < first:
        return Newer([], 0)
    if one_day:
        first = max(first, last - timedelta(days=_back(target, kind)))
    settings = settings or HttpSettings()
    cap = RATE_CAPS.get(target.source, 2.0)
    async with open_configured_http_client(
        settings,
        requests_per_second=min(settings.requests_per_second, cap),
        transport=transport,
    ) as http:
        source = ExchangeSource(target.source, http)
        interval = AcquisitionInterval(start=moment(first), end=moment(last + timedelta(days=1)))
        found: list[DiscoveredArchive] = []
        async for item in find(source, target, kind, interval):
            if stopped():
                raise Stopped
            if only is None or _wanted(item, only):
                found.append(item)
        spans = [_span(item) for item in found]
        spans += [
            (int(str(f["start_time"])), int(str(f["end_time"])))
            for f in held or []
            if f.get("start_time") is not None and f.get("end_time") is not None
        ]
        wanted = set(days_between(first, last, only))
        days = [day for day in covered(spans, first, last) if day in wanted]
        if one_day:
            days = days[-1:]
            found = [item for item in found if days and _wanted(item, [(days[0], days[0])])]
        needed = [item for item in found if not _current(item, held or [])]
        size, exact = await _sizes(http, needed) if needed else (0, True)
        return Newer(days, size, exact, len(needed))


async def _checksum(http: HttpClient, item: DiscoveredArchive) -> str | None:
    """Binance publishes the SHA-256 of each file beside it."""
    if item.request.exchange != "binance":
        return None
    try:
        response = await http.get(f"{item.download_url}.CHECKSUM", max_response_bytes=4096)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            return None
        raise
    words = response.text.split()
    if not words or len(words[0]) != 64:
        raise ArchiveFileError("The source's checksum could not be read.")
    return words[0].lower()


async def _fetch(
    http: HttpClient,
    item: DiscoveredArchive,
    folder: Path,
    held: list[dict[str, object]],
    progress: Progress,
    check: Callable[[], None],
) -> dict[str, object]:
    if item.download_url is None:
        raise DiscoveryError("The source gave no address for this file.")
    filename = download_filename(item.filename)
    theirs = await _checksum(http, item)
    path = folder / filename
    used = {str(file.get("path")) for file in held}
    # A file that is complete on disk but was never added, such as before a
    # crash, is not downloaded again. One a version uses is never reused here:
    # this is only reached when the source's copy differs from it.
    if not (
        path.is_file()
        and str(path) not in used
        and theirs is not None
        and fingerprint(path)[1] == theirs
    ):
        partial = folder / f".{filename}.{uuid.uuid4().hex}.part"

        def counted(size: int) -> None:
            progress.bytes += size
            check()

        try:
            _, sha = await transfer(http, item.download_url, partial, on_bytes=counted)
            if theirs is not None and sha != theirs:
                raise ArchiveFileError("It does not match the source's checksum.")
            if path.is_file() and fingerprint(path)[1] == sha:
                partial.unlink()
            else:
                if path.exists():
                    # A corrected file goes beside the old one, never over it.
                    stem, dot, suffix = filename.partition(".")
                    path = folder / f"{stem}.{sha[:8]}{dot}{suffix}"
                if not path.exists():
                    publish(partial, path)
        finally:
            partial.unlink(missing_ok=True)
    size, sha = fingerprint(path)
    start, end = _span(item)
    return {
        "path": str(path),
        "fingerprint": f"sha256:{sha}",
        "bytes": size,
        "start_time": start,
        "end_time": end,
        "key": item.filename,
        "url": address(item.download_url),
        "source_checksum": theirs,
        "source_etag": item.source_etag,
    }


def add_raw(
    data: Store,
    downloads: Path,
    target: DataTarget | SourceTarget,
    kind: str,
    name: str,
    files: list[dict[str, object]],
    keep: bool,
    **said: object,
) -> None:
    staging = downloads / ".adding" / uuid.uuid4().hex
    staging.mkdir(parents=True)
    suffix = "".join(Path(str(files[0]["path"])).suffixes[-2:]).lstrip(".")
    manifest: dict[str, object] = {
        "finthesis": 1,
        "kind": "raw",
        "keep": keep,
        "name": name,
        "type": kind,
        "format": "csv.gz" if suffix.endswith("csv.gz") else suffix.rsplit(".", 1)[-1],
        "source": target.source,
        "terms": f"The original files of {ALL_NAMES[target.source]}, unchanged. Their terms apply.",
        "markets": [target.market()],
        "versions": [{"version": 1, "created_at": datetime.now(UTC).isoformat(), "files": files}],
        # What a source says about itself replaces the general words.
        **said,
    }
    try:
        (staging / MANIFEST).write_text(json.dumps(manifest, indent=2))
        data.add(staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
