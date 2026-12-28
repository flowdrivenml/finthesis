"""Kraken spot trades: one pair read out of Kraken's own ZIPs, then the public Trades method.

https://support.kraken.com/articles/360047543791 and
https://docs.kraken.com/api/docs/rest-api/get-recent-trades, read on 28 December 2026.

The full archive is one ZIP of about 28 GB, split into parts, and each quarter
has its own ZIP. The server allows reading part of a file, so only the wanted
pair's bytes are fetched. They are the same deflate stream and CRC32 a gzip file
holds, so they are saved as ``.csv.gz``: Kraken's CSV, unchanged. The ZIP's CRC
is checked. The full archive's SHA-256 cannot be, because it is not all read.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import struct
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from forge.shared.errors import FinThesisError
from forge.shared.http.client import ResponseSizeLimitError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan, Web

FILES = "https://assets.kraken.com/marketing/institutions"
API = "https://api.kraken.com/0/public"
ARTICLE = "https://support.kraken.com/articles/360047543791-downloadable-historical-market-data-time-and-sales-"
# The first quarter with a ZIP of its own on Kraken's page.
_QUARTERS_FROM = date(2026, 1, 1)
# Public requests a second, as Kraken asks for calls without a key.
PACE = 1.0
# About how long one row of the CSV is, for guessing how many trades a day has.
_ROW = 55
_GZIP = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"
# Kraken's own names for two coins, so a search for the usual one finds them.
_OLD_NAMES = {"XBT": "BTC", "XDG": "DOGE"}
_BUSY = ("Too many requests", "Rate limit")
TERMS = (
    "Kraken's public trades, for your own use. Commercial use needs Kraken's permission: "
    "marketdata@kraken.com"
)

INFO = SourceInfo(
    id="kraken",
    name="Kraken",
    about="Every spot trade since each pair's first day.",
    terms=(
        "Use it for yourself. Any commercial use of Kraken's public data needs their "
        "permission first: marketdata@kraken.com."
    ),
    terms_url="https://docs-legacy.kraken.com/api/docs/guides/global-intro/",
    docs_url=ARTICLE,
    data=[SourceChoice(id="trades", name="Trades", about="Every spot trade: time, price, volume.")],
    venues=[SourceChoice(id="spot", name="Kraken spot", since="2013-09-11")],
    notes=[
        "Only your pair is read out of Kraken's ZIPs, so you do not download the 28 GB archive.",
        "Days before 2026 need the pair's whole history, which is large for a busy pair.",
        "Days newer than Kraken's last ZIP are asked 1,000 trades at a time. That is slow.",
    ],
)


@dataclass(frozen=True)
class Archive:
    """One ZIP, whole or in parts, and where each pair's file is inside it."""

    name: str
    parts: list[tuple[str, int]]
    start: date
    end: date
    # name -> offset of its header, packed size, size, CRC32, method
    members: dict[str, list[int]]


def _folder(ctx: Context) -> Path:
    base.ignored(ctx, "kraken")
    return ctx.downloads / "kraken"


async def _part(web: Web, url: str, start: int, end: int) -> httpx.Response:
    """Bytes ``start`` to ``end`` of one file, both included."""
    whole = "Kraken no longer sends part of a file. Download its ZIPs by hand: " + ARTICLE
    headers = {"Range": f"bytes={start}-{end}"}
    try:
        response = await web.get(url, headers=headers, limit=end - start + 2)
    except ResponseSizeLimitError:
        # The whole file was on its way instead.
        raise FinThesisError(whole) from None
    if response.status_code != 206:
        raise FinThesisError(whole)
    return response


async def _size(web: Web, url: str) -> int | None:
    """A file's size, or None when Kraken has not published it."""
    try:
        response = await _part(web, url, 0, 0)
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (403, 404):
            return None
        raise
    return int(response.headers["content-range"].rsplit("/", 1)[1])


async def _read(web: Web, parts: list[tuple[str, int]], offset: int, length: int) -> bytes:
    """Bytes of an archive that may cross from one part into the next."""
    out = b""
    for url, start, end in _spans(parts, offset, length):
        out += (await _part(web, url, start, end)).content
    if len(out) != length:
        raise FinThesisError("Kraken sent less than was asked for.")
    return out


def _spans(parts: list[tuple[str, int]], offset: int, length: int) -> list[tuple[str, int, int]]:
    spans: list[tuple[str, int, int]] = []
    at = 0
    for url, size in parts:
        start, end = max(offset - at, 0), min(offset + length - at, size)
        if start < end:
            spans.append((url, start, end - 1))
        at += size
    return spans


class _More(Exception):
    pass


class _Tail(io.RawIOBase):
    """The end of an archive, for reading its table of contents."""

    def __init__(self, data: bytes, size: int) -> None:
        self.data, self.size, self.at = data, size, 0

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0) -> int:
        self.at = offset + (0 if whence == 0 else self.at if whence == 1 else self.size)
        return self.at

    def tell(self) -> int:
        return self.at

    def read(self, size: int = -1) -> bytes:
        size = self.size - self.at if size < 0 else size
        start = self.at - (self.size - len(self.data))
        if start < 0:
            raise _More
        out = self.data[start : start + size]
        self.at += len(out)
        return out


async def _contents(web: Web, parts: list[tuple[str, int]]) -> dict[str, list[int]]:
    total = sum(size for _, size in parts)
    length = min(total, 200_000)
    while True:
        tail = await _read(web, parts, total - length, length)
        try:
            with zipfile.ZipFile(_Tail(tail, total)) as archive:
                return {
                    i.filename: [
                        i.header_offset,
                        i.compress_size,
                        i.file_size,
                        i.CRC,
                        i.compress_type,
                    ]
                    for i in archive.infolist()
                }
        except _More:
            if length >= min(total, 8 * 1024**2):
                break
            length = min(total, length * 4)
        except zipfile.BadZipFile:
            break
    raise FinThesisError("Kraken's ZIP could not be read. Its format may have changed.")


async def _data_start(web: Web, parts: list[tuple[str, int]], offset: int) -> int:
    header = await _read(web, parts, offset, 30)
    if header[:4] != b"PK\x03\x04":
        raise FinThesisError("Kraken's ZIP could not be read. Its format may have changed.")
    name, extra = struct.unpack("<HH", header[26:30])
    return offset + 30 + name + extra


async def _coverage(
    web: Web, parts: list[tuple[str, int]], members: dict[str, list[int]]
) -> tuple[date, date]:
    """The days the archive says it holds, from its manifest."""
    try:
        offset, packed = members["MANIFEST.json"][:2]
        start = await _data_start(web, parts, offset)
        said = json.loads(
            zlib.decompressobj(-15).decompress(await _read(web, parts, start, packed))
        )
        return date.fromisoformat(said["coverage"]["start"]), date.fromisoformat(
            said["coverage"]["end"]
        )
    except (KeyError, ValueError, zlib.error):
        raise FinThesisError("Kraken's ZIP has no readable manifest.") from None


async def _archive(ctx: Context, web: Web, name: str, *, again: bool = False) -> Archive | None:
    """One archive's table of contents, kept after the first reading."""
    kept = _folder(ctx) / ".contents" / f"{name}.json"
    if not again:
        try:
            said = json.loads(kept.read_text())
            return Archive(
                name,
                [(u, int(s)) for u, s in said["parts"]],
                date.fromisoformat(said["start"]),
                date.fromisoformat(said["end"]),
                said["members"],
            )
        except (OSError, ValueError, KeyError):
            pass
    if name == "full":
        response = await web.get(f"{FILES}/Trades_Full_PARTS_SHA256SUMS.txt", limit=64 * 1024)
        names = sorted(
            line.split()[-1] for line in response.text.splitlines() if ".zip.part" in line
        )
    else:
        names = [f"Kraken_Trades_{name}.zip"]
    parts: list[tuple[str, int]] = []
    for file in names:
        url = f"{FILES}/{file}"
        size = await _size(web, url)
        if size is None:
            return None
        parts.append((url, size))
    if not parts:
        raise FinThesisError("Kraken's list of archive parts could not be read.")
    members = await _contents(web, parts)
    start, end = await _coverage(web, parts, members)
    said = {"parts": parts, "start": str(start), "end": str(end), "members": members}
    base.write_atomic(kept, json.dumps(said).encode())
    return Archive(name, parts, start, end, members)


def _quarter(day: date) -> str:
    return f"{day.year}Q{(day.month - 1) // 3 + 1}"


def _quarter_days(name: str) -> tuple[date, date]:
    year, q = int(name[:4]), int(name[-1])
    after = date(year + (q == 4), q * 3 % 12 + 1, 1)
    return date(year, q * 3 - 2, 1), after - timedelta(days=1)


@dataclass
class _Needed:
    """What answers a range of days: archives, then days of the Trades method."""

    archives: list[Archive]
    api: list[date]


async def _needed(ctx: Context, web: Web, days: list[date]) -> _Needed:
    full = await _archive(ctx, web, "full", again=ctx.refresh)
    if full is None:
        raise FinThesisError("Kraken's full archive is not where it was. See " + ARTICLE)
    chosen: dict[str, Archive] = {}
    api: list[date] = []
    old = bool(days) and days[0] < _QUARTERS_FROM
    for day in days:
        if old and day <= full.end:
            chosen["full"] = full
            continue
        name = _quarter(day)
        quarter = chosen.get(name) or await _archive(ctx, web, name, again=ctx.refresh)
        if quarter:
            chosen[name] = quarter
        elif day <= full.end:
            chosen["full"] = full
        else:
            api.append(day)
    return _Needed(list(chosen.values()), api)


def _key(archive: Archive) -> str:
    return f"full:{archive.end}" if archive.name == "full" else archive.name


def _covers(key: str) -> tuple[date, date]:
    """The days one kept file answers for, whether or not each had a trade."""
    if key.startswith("full:"):
        return date.min, date.fromisoformat(key[5:])
    if "Q" in key:
        return _quarter_days(key)
    return date.fromisoformat(key), date.fromisoformat(key)


def _here(ctx: Context, name: str, days: list[date]) -> set[date]:
    spans = [_covers(str(f["key"])) for f in engine.held_files(ctx.data, name) if f.get("key")]
    return {d for d in days if any(a <= d <= b for a, b in spans)}


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    """Pairs in the full archive, delisted ones too, and those listed now."""
    async with Web(ctx, INFO.name, PACE) as web:
        full = await _archive(ctx, web, "full", again=True)
        now = await _answer(ctx, web, f"{API}/AssetPairs", {})
    if full is None:
        raise FinThesisError("Kraken's full archive is not where it was. See " + ARTICLE)
    try:
        listed = {
            str(p["altname"]): str(p["wsname"]).split("/")
            for p in now["result"].values()
            if p.get("wsname")
        }
    except (KeyError, AttributeError):
        raise FinThesisError("Kraken's list of pairs could not be read.") from None
    archived = {n.removesuffix(".csv") for n in full.members if n.endswith(".csv")}
    found: list[SourceMarket] = []
    for symbol in sorted(archived | set(listed)):
        pair = listed.get(symbol)
        coin, quote = (pair[0], pair[1]) if pair and len(pair) == 2 else (symbol, None)
        usual = next((u for old, u in _OLD_NAMES.items() if symbol.startswith(old)), None)
        found.append(
            SourceMarket(
                symbol=symbol,
                label=f"{symbol} ({usual})" if usual else symbol,
                type="spot",
                base=coin,
                quote=quote,
            )
        )
    return found


async def _answer(ctx: Context, web: Web, url: str, params: dict[str, str]) -> Any:
    """A public method's answer. Kraken says "too many" inside an ordinary one."""
    for attempt in range(6):
        response = await web.get(url, params=params, limit=16 * 1024**2)
        try:
            said = json.loads(response.content)
            errors = said["error"]
        except (ValueError, KeyError, TypeError):
            raise FinThesisError("Kraken's answer could not be read.") from None
        if not errors:
            return {**said, "_sent": response.content}
        if attempt == 5 or not any(word in str(errors) for word in _BUSY):
            raise FinThesisError(f"Kraken said: {errors[0]}")
        for _ in range(int(5 / PACE)):
            ctx.check()
            await asyncio.sleep(1)
    raise AssertionError("unreachable")


def _rows_a_day(needed: _Needed, symbol: str) -> float:
    """A guess from the newest quarter's file for this pair."""
    quarters = sorted((a for a in needed.archives if a.name != "full"), key=lambda a: a.end)
    if not quarters:
        return 0
    found = quarters[-1].members.get(f"{symbol}.csv")
    return found[2] / _ROW / ((quarters[-1].end - quarters[-1].start).days + 1) if found else 0


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    first, last = base.over(ctx, first, last)
    wanted = base.days(first, last)
    notes: list[str] = []
    size, files, seconds, here = 0, 0, 0.0, set(wanted)
    async with Web(ctx, INFO.name, PACE) as web:
        for target in targets:
            name = target.dataset(data)
            have = _here(ctx, name, wanted)
            here &= have
            nothing = base.Nothing(ctx, f"kraken/{target.symbol}")
            missing = [
                d for d in wanted if ctx.refresh or (d not in have and d.isoformat() not in nothing)
            ]
            if not missing:
                continue
            needed = await _needed(ctx, web, missing)
            for archive in needed.archives:
                if member := archive.members.get(f"{target.symbol}.csv"):
                    size += member[1]
                    files += 1
                    if archive.name == "full":
                        notes.append(
                            f"{target.symbol}: days before 2026 need its whole history, "
                            f"{member[1] / 1024**2:,.0f} MB packed."
                        )
            if needed.api:
                # The newest quarter tells how busy the pair is, even if the range needs none.
                if not any(a.name != "full" for a in needed.archives):
                    latest = await _archive(ctx, web, _quarter(needed.api[0] - timedelta(days=92)))
                    if latest:
                        needed.archives.append(latest)
                pages = max(1, math.ceil(_rows_a_day(needed, target.symbol) / 1000))
                asks = pages * len(needed.api)
                seconds += asks / PACE
                files += len(needed.api)
                notes.append(
                    f"{target.symbol}: {len(needed.api)} days are newer than Kraken's last ZIP. "
                    f"About {asks:,} small requests, one a second."
                )
    notes.append("Each pair's file is checked with the ZIP's CRC, not the archive's full checksum.")
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=files,
        bytes=size or None,
        seconds=math.ceil(seconds) or None,
        days_here=len(here),
        days_wanted=len(wanted),
        notes=notes,
    )


def _unpack_check(ctx: Context, path: Path, size: int, crc: int) -> float | None:
    """Check the CRC and length of the gzip file, and give its first trade's time."""
    unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
    total, seen, head = 0, 0, b""
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(256 * 1024):
                ctx.check()
                while chunk:
                    out = unpack.decompress(chunk, 4 * 1024**2)
                    total += len(out)
                    seen = zlib.crc32(out, seen)
                    if len(head) < 4096:
                        head += out[:4096]
                    chunk = unpack.unconsumed_tail
    except zlib.error:
        raise FinThesisError("It does not match the ZIP's checksum.") from None
    if not unpack.eof or total != size or seen != crc:
        raise FinThesisError("It does not match the ZIP's checksum.")
    lines = head.split(b"\n", 2)
    if not lines[0].startswith(b"timestamp,price,volume,type,order_type,misc,trade_id"):
        raise FinThesisError("Kraken's file has other columns than before.")
    try:
        return float(lines[1].split(b",", 1)[0])
    except (IndexError, ValueError):
        return None


async def _member(
    ctx: Context, web: Web, archive: Archive, symbol: str, path: Path
) -> tuple[Path, float | None]:
    """One pair's CSV out of an archive, saved as the gzip of the same bytes."""
    offset, packed, size, crc, method = archive.members[f"{symbol}.csv"]
    if method != zipfile.ZIP_DEFLATED:
        raise FinThesisError("Kraken's ZIP is packed in a new way.")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.parent / f".{uuid.uuid4().hex}.part"
    piece = partial.with_suffix(".piece")
    try:
        start = await _data_start(web, archive.parts, offset)
        with partial.open("xb") as out:
            out.write(_GZIP)
            for url, a, b in _spans(archive.parts, start, packed):
                arrived = await web.download(url, piece, headers={"Range": f"bytes={a}-{b}"})
                if arrived.bytes != b - a + 1:
                    raise FinThesisError("The file arrived incomplete.")
                with piece.open("rb") as handle:
                    while chunk := handle.read(1024**2):
                        out.write(chunk)
                piece.unlink()
            out.write(struct.pack("<II", crc, size & 0xFFFFFFFF))
        first = await asyncio.to_thread(_unpack_check, ctx, partial, size, crc)
        return base.place(partial, path, base.fingerprint(partial)), first
    finally:
        partial.unlink(missing_ok=True)
        piece.unlink(missing_ok=True)


async def _day(ctx: Context, web: Web, symbol: str, day: date) -> bytes | None:
    """Every answer for one day, a line each, exactly as sent."""
    begins = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    since, end = str(begins * 10**9), begins + 86_400
    pages: list[bytes] = []
    found = False
    while True:
        said = await _answer(
            ctx, web, f"{API}/Trades", {"pair": symbol, "since": since, "count": "1000"}
        )
        try:
            rows = next(v for k, v in said["result"].items() if k != "last")
            after = str(said["result"]["last"])
            times = [float(r[2]) for r in rows]
        except (StopIteration, KeyError, TypeError, ValueError, IndexError):
            raise FinThesisError("Kraken's answer could not be read.") from None
        ctx.progress.bytes += len(said["_sent"])
        if any(t < end for t in times):
            found = True
            pages.append(said["_sent"].strip())
        if not times or times[-1] >= end or after == since:
            break
        since = after
        ctx.progress.message = f"{symbol} {day}, {len(pages):,} thousand trades"
    return b"\n".join(pages) + b"\n" if found else None


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    progress = ctx.progress
    first, last = base.over(ctx, first, last)
    name = target.dataset(data)
    progress.dataset = name
    symbol = target.symbol
    wanted = base.days(first, last)
    have = _here(ctx, name, wanted)
    nothing = base.Nothing(ctx, f"kraken/{symbol}")
    missing = [d for d in wanted if ctx.refresh or (d not in have and d.isoformat() not in nothing)]
    progress.days, progress.days_wanted = len(wanted) - len(missing), len(wanted)
    if not missing:
        progress.message = "You already have this."
        return
    folder = _folder(ctx) / name.split("/")[2] / data
    added: list[dict[str, object]] = []
    notes: list[str] = []
    try:
        async with Web(ctx, INFO.name, PACE) as web:
            needed = await _needed(ctx, web, missing)
            members = [a for a in needed.archives if f"{symbol}.csv" in a.members]
            progress.files = len(members) + len(needed.api)
            base.ask_first(ctx, sum(a.members[f"{symbol}.csv"][1] for a in members))
            for archive in needed.archives:
                ctx.check()
                covered = [
                    d
                    for d in missing
                    if archive.start <= d <= archive.end
                    or archive.name == "full"
                    and d <= archive.end
                ]
                if archive not in members:
                    for day in covered:
                        nothing.add(ctx, day.isoformat())
                    notes.append(f"{archive.name}: no {symbol} trades.")
                    continue
                progress.message = (
                    f"{symbol} {'whole history' if archive.name == 'full' else archive.name}"
                )
                file = f"full_{archive.end}" if archive.name == "full" else archive.name
                try:
                    path, began = await _member(
                        ctx, web, archive, symbol, folder / f"{file}.csv.gz"
                    )
                except FinThesisError:
                    # The kept table of contents may be of an older release.
                    (_folder(ctx) / ".contents" / f"{archive.name}.json").unlink(missing_ok=True)
                    raise
                start = (
                    max(int(began * 1e6), base.start_of(archive.start))
                    if began
                    else base.start_of(archive.start)
                )
                added.append(
                    base.entry(
                        path,
                        _key(archive),
                        start,
                        base.end_of(archive.end),
                        archive.parts[0][0],
                    )
                )
                progress.done += 1
            for day in needed.api:
                ctx.check()
                progress.message = f"{symbol} {day}"
                body = await _day(ctx, web, symbol, day)
                if body is None:
                    if day < ctx.now() - timedelta(days=2):
                        nothing.add(ctx, day.isoformat())
                    notes.append(f"{day}: no trades.")
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                partial = folder / f".{uuid.uuid4().hex}.part"
                partial.write_bytes(body)
                path = base.place(partial, folder / f"{day}.jsonl", base.fingerprint(partial))
                nothing.forget(day.isoformat())
                added.append(
                    base.entry(
                        path, day.isoformat(), base.start_of(day), base.end_of(day), f"{API}/Trades"
                    )
                )
                progress.done += 1
    finally:
        # What arrived is kept, also after Stop or a failure.
        base.keep_files(
            ctx,
            target,
            data,
            name,
            added,
            terms=TERMS,
            holds="Kraken's own CSV of the pair, and its Trades answers for newer days.",
        )
        nothing.save()
    progress.days = len(wanted)
    progress.message = " ".join([f"{len(wanted)} days.", *notes[:4]])
