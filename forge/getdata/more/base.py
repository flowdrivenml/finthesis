"""What the sources with their own page share: asking politely, keeping files
unchanged, and remembering where a source has nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field, computed_field

from forge.datastore.store import Store
from forge.historical.archives.storage.files import publish
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client
from forge.shared.http.retry import parse_retry_after

from .. import engine
from ..targets import MORE_NAMES, SourceTarget

# Smallest free space left on the disk after a download.
KEEP_FREE = engine.KEEP_FREE
BIG = engine.BIG
_LONGEST_WAIT = 120.0


class SourceMarket(BaseModel):
    """One line of a source's own list."""

    symbol: str
    label: str
    type: str
    base: str | None = None
    quote: str | None = None
    number: int | None = None
    price_step: str | None = None
    size_step: str | None = None
    # The question this market is one answer of, and what to know about it.
    group: str = ""
    note: str = ""


class SourceChoice(BaseModel):
    id: str
    name: str
    about: str = ""
    # The data this exchange inside the source has; empty means all.
    data: list[str] = Field(default_factory=list[str])
    since: str = ""
    until: str = ""
    note: str = ""
    # For a choice of data whose id is not itself a kind, such as bars-1d.
    kind: str = ""


class Rules(BaseModel):
    source: str
    title: str
    lines: list[str] = Field(default_factory=list[str])
    # What stands beside the empty box.
    agree: str
    links: dict[str, str]
    # Whether the page offers to take the yes back.
    revocable: bool = False

    @computed_field
    @property
    def version(self) -> str:
        text = json.dumps([self.title, self.lines, self.agree, self.links], sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    def text(self) -> str:
        return "\n".join([self.title, *self.lines])


class SourceInfo(BaseModel):
    """What a source's page says before anything is asked of the source."""

    id: str
    name: str
    about: str
    terms: str
    terms_url: str
    docs_url: str
    data: list[SourceChoice]
    venues: list[SourceChoice] = Field(default_factory=list[SourceChoice])
    notes: list[str] = Field(default_factory=list[str])
    # Set when the download costs money, with where the prices are.
    cost: str = ""
    cost_url: str = ""
    takes_key: bool = False
    takes_login: bool = False
    # Without the key nothing can be asked; where a person gets one.
    key_required: bool = False
    key_url: str = ""
    # Markets are looked up by words, not read as one list.
    searches: bool = False
    days_note: str = "Whole days, UTC"
    # Data that needs one of the source's paid plans.
    paid_data: list[str] = Field(default_factory=list[str])
    # What must be accepted before anything is asked.
    rules: Rules | None = None


class SourcePlan(BaseModel):
    """What a download would be, said before it starts."""

    symbols: list[str]
    first: date
    last: date
    files: int
    # None when the source does not say.
    bytes: int | None = None
    seconds: int | None = None
    days_here: int = 0
    days_wanted: int = 0
    notes: list[str] = Field(default_factory=list[str])


@dataclass
class Context:
    """One download's surroundings."""

    data: Store
    data_root: Path
    folder: str
    progress: engine.Progress = field(default_factory=engine.Progress)
    settings: HttpSettings = field(default_factory=HttpSettings)
    transport: httpx.AsyncBaseTransport | None = None
    stopped: Callable[[], bool] = lambda: False
    confirmed: bool = False
    keep: bool = True
    # Ask again for days that are here or were empty.
    refresh: bool = False
    today: date | None = None
    # The person's own key or login name, for the sources that take one.
    key: str | None = None
    login: str = ""

    @property
    def downloads(self) -> Path:
        return self.data_root / self.folder

    def check(self) -> None:
        if self.stopped():
            raise engine.Stopped

    def now(self) -> date:
        return self.today or datetime.now(UTC).date()


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def over(ctx: Context, first: date, last: date) -> tuple[date, date]:
    """Only finished days are offered."""
    last = min(last, ctx.now() - timedelta(days=1))
    if last < first:
        raise FinThesisError("Choose days that are already over.")
    return first, last


def held(ctx: Context, name: str) -> set[date]:
    """The days whose every page is here, from keys such as ``first_last_0001``."""
    found: set[date] = set()
    for file in engine.held_files(ctx.data, name):
        parts = str(file.get("key") or "").split("_")
        if len(parts) == 3:
            found.update(days(date.fromisoformat(parts[0]), date.fromisoformat(parts[1])))
    return found


def start_of(day: date) -> int:
    return engine.nanoseconds(engine.moment(day))


def end_of(day: date) -> int:
    return start_of(day + timedelta(days=1)) - 1


def ignored(ctx: Context, source: str) -> None:
    """Git, if the data folder is ever inside a repository, leaves these alone."""
    folder = ctx.downloads / source
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".gitignore").write_text("*\n")


def write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid.uuid4().hex}.part")
    try:
        temporary.write_bytes(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class Nothing:
    """Where a source had nothing, and when that was seen. Not an error."""

    def __init__(self, ctx: Context, name: str) -> None:
        self.path = ctx.downloads / ".nothing" / f"{name.replace('/', '__')}.json"
        try:
            self.seen: dict[str, str] = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.seen = {}

    def __contains__(self, key: str) -> bool:
        return key in self.seen

    def add(self, ctx: Context, key: str) -> None:
        self.seen[key] = ctx.now().isoformat()

    def forget(self, key: str) -> None:
        self.seen.pop(key, None)

    def save(self) -> None:
        if self.seen or self.path.is_file():
            write_atomic(self.path, json.dumps(self.seen, sort_keys=True).encode())


class Web:
    """Requests to one source: paced, waiting when told to, and never with a
    redirect that carries a key elsewhere."""

    def __init__(self, ctx: Context, label: str, per_second: float) -> None:
        self.ctx = ctx
        self.label = label
        self.per_second = min(per_second, ctx.settings.requests_per_second)

    @asynccontextmanager
    async def _client(self) -> AsyncGenerator[HttpClient]:
        async with open_configured_http_client(
            self.ctx.settings,
            requests_per_second=self.per_second,
            transport=self.ctx.transport,
        ) as http:
            yield http

    async def __aenter__(self) -> Web:
        self._open = self._client()
        self.http = await self._open.__aenter__()
        return self

    async def __aexit__(self, *error: Any) -> None:
        await self._open.__aexit__(*error)

    async def _wait(self, response: httpx.Response) -> None:
        """Sleep as long as the source asks, still hearing Stop."""
        asked = parse_retry_after(response.headers.get("retry-after"), now=datetime.now(UTC))
        seconds = 60.0 if asked is None else asked
        if seconds > _LONGEST_WAIT:
            raise FinThesisError(
                f"{self.label} asks to wait {int(seconds / 60)} minutes. Press Continue later."
            )
        message = self.ctx.progress.message
        self.ctx.progress.message = f"{self.label} asked to wait."
        for _ in range(int(seconds)):
            self.ctx.check()
            await asyncio.sleep(1)
        self.ctx.progress.message = message
        # A client that was told to wait long stays closed, so open a new one.
        await self._open.__aexit__(None, None, None)
        await self.__aenter__()

    async def _patiently[T](self, ask: Callable[[], Awaitable[T]]) -> T:
        for attempt in range(6):
            try:
                return await ask()
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 429 or attempt == 5:
                    raise
                await self._wait(error.response)
        raise AssertionError("unreachable")

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        limit: int = 40 * 1024**2,
    ) -> httpx.Response:
        self.ctx.check()
        return await self._patiently(
            lambda: self.http.get(url, params=params, headers=headers, max_response_bytes=limit)
        )

    async def post(
        self, url: str, *, json: object = None, headers: Mapping[str, str] | None = None
    ) -> httpx.Response:
        self.ctx.check()
        return await self._patiently(
            lambda: self.http.post(url, json=json, headers=headers, max_response_bytes=1024**2)
        )

    async def download(
        self, url: str, partial: Path, *, headers: Mapping[str, str] | None = None
    ) -> Arrived:
        """Stream one file into ``partial``, which must not exist."""

        async def once() -> Arrived:
            sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
            partial.unlink(missing_ok=True)  # noqa: ASYNC240 - a quick local call
            async with self.http.stream(url, headers=headers) as response:
                # A part of a file must be answered with that part, not the whole.
                if response.status_code != (206 if headers and "Range" in headers else 200):
                    raise FinThesisError(f"{self.label} did not send the file.")
                with partial.open("xb") as output:
                    async for chunk in response.aiter_raw(chunk_size=1024**2):
                        output.write(chunk)
                        sha.update(chunk)
                        md5.update(chunk)
                        size += len(chunk)
                        self.ctx.progress.bytes += len(chunk)
                        self.ctx.check()
                    output.flush()
                    os.fsync(output.fileno())
                length = response.headers.get("content-length")
                if length is not None and length != str(size):
                    raise FinThesisError("The file arrived incomplete.")
                return Arrived(size, sha.hexdigest(), md5.hexdigest(), response.headers)

        self.ctx.check()
        try:
            return await self._patiently(once)
        except BaseException:
            partial.unlink(missing_ok=True)  # noqa: ASYNC240 - a quick local call
            raise


@dataclass(frozen=True)
class Arrived:
    bytes: int
    sha256: str
    md5: str
    headers: httpx.Headers


def place(partial: Path, path: Path, sha: str) -> Path:
    """Give an arrived file its name. A corrected one goes beside the old, never over it."""
    if path.is_file() and fingerprint(path) == sha:
        partial.unlink()
        return path
    if path.exists():
        stem, dot, suffix = path.name.partition(".")
        path = path.with_name(f"{stem}.{sha[:8]}{dot}{suffix}")
    if path.exists():
        partial.unlink()
    else:
        publish(partial, path)
    return path


def fingerprint(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def entry(
    path: Path, key: str, start: int, end: int, url: str, **more: object
) -> dict[str, object]:
    """One file as ``dataset.json`` describes it."""
    return {
        "path": str(path),
        "fingerprint": f"sha256:{fingerprint(path)}",
        "bytes": path.stat().st_size,
        "start_time": start,
        "end_time": end,
        "key": key,
        "url": url,
        **more,
    }


def keep_files(
    ctx: Context,
    target: SourceTarget,
    kind: str,
    name: str,
    files: list[dict[str, object]],
    **said: object,
) -> None:
    """Add what arrived to the dataset."""
    if files:
        engine.add_raw(ctx.data, ctx.downloads, target, kind, name, files, ctx.keep, **said)


def ask_first(ctx: Context, size: int | None, *, unknown_is_big: bool = False) -> None:
    """Ask before a large download, or one that could be large."""
    ctx.data_root.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(ctx.data_root).free
    if ctx.confirmed:
        return
    if size is None:
        if unknown_is_big or free < KEEP_FREE:
            raise engine.TooBig(0, free)
    elif size > BIG or free - size < KEEP_FREE:
        raise engine.TooBig(size, free)


def label(source: str) -> str:
    return MORE_NAMES[source]


def missed(failed: Sequence[str], missing: int, total: int) -> FinThesisError:
    return FinThesisError(f"{missing} of {total} files did not arrive. {failed[0]}")
