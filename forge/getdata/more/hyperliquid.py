"""Hyperliquid's own files in Amazon S3. The person pays Amazon for every request.

https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data, read on
28 December 2026. Both buckets are "requester pays", so nothing here runs without
a yes, nothing is tried twice, and each file is downloaded once. Requests go
through Amazon's own command line tool and a login already set up on this
computer, chosen by name. Studio never sees a key.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from forge.shared.errors import FinThesisError
from forge.shared.http.configured import OfflineError

from .. import engine
from ..targets import SourceTarget
from . import base
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan, Web

# Amazon's tool. Tests put a pretend one here.
AWS = ["aws"]
API = "https://api.hyperliquid.xyz/info"
_ARCHIVE, _NODE = "hyperliquid-archive", "hl-mainnet-node-data"
_FILLS = "node_fills_by_block/"
_FREE = "CryptoHFTData has Hyperliquid since 29 September 2025, free."
_TERMS_URL = "https://app.hyperliquid.xyz/terms"
TERMS = (
    "Hyperliquid's files from Amazon S3, for your own research. Its website terms: " + _TERMS_URL
)

INFO = SourceInfo(
    id="hyperliquid",
    name="Hyperliquid",
    about="Hyperliquid's own order book, funding and trade files. Amazon charges you.",
    terms=(
        "Hyperliquid lets anyone download these files who pays Amazon for the transfer. Its "
        "website terms exclude people in the US, Ontario and sanctioned places."
    ),
    terms_url=_TERMS_URL,
    docs_url="https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data",
    data=[
        SourceChoice(id="order-book", name="Order book", about="Snapshots, one file an hour."),
        SourceChoice(id="trades", name="Trades", about="Every fill of all coins together. Big."),
        SourceChoice(
            id="funding", name="Funding", about="The daily file of funding and open interest."
        ),
        SourceChoice(
            id="open-interest",
            name="Open interest",
            about="The daily file of funding and open interest.",
        ),
    ],
    venues=[SourceChoice(id="perps", name="Hyperliquid perpetuals")],
    notes=[
        _FREE,
        "Hyperliquid uploads about once a month, and days can be missing.",
        "Trade, funding and open interest files hold every coin. Each is downloaded once.",
        "You need Amazon's command line tool (aws) with a login that is already set up.",
    ],
    cost="Amazon charges your AWS account for this download, and for asking which files exist.",
    cost_url="https://aws.amazon.com/s3/pricing/",
    takes_login=True,
)


async def _run(command: list[str]) -> tuple[int, bytes, bytes]:
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # One try only: a second one would be charged again.
            env={**os.environ, "AWS_MAX_ATTEMPTS": "1", "AWS_PAGER": ""},
        )
    except FileNotFoundError:
        raise FinThesisError(
            "Amazon's command line tool is not installed. Install it and set up a login: "
            "https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
        ) from None
    try:
        out, error = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
    return process.returncode or 0, out, error


async def logins() -> list[str]:
    """The names of the logins on this computer. Nothing is sent anywhere."""
    code, out, _ = await _run([*AWS, "configure", "list-profiles"])
    if code:
        raise FinThesisError("Amazon's tool could not list its logins.")
    return [name for name in out.decode(errors="replace").split() if not name.startswith("-")]


class _Refused(FinThesisError):
    """Amazon refused the login: asking again would change nothing."""


async def _aws(ctx: Context, *words: str) -> Any:
    """One paid request, or several pages of one list."""
    ctx.check()
    if os.environ.get("FINTHESIS_OFFLINE") == "1":
        raise OfflineError("Provider access disabled. Unset FINTHESIS_OFFLINE=1 and retry.")
    if ctx.login not in await logins():
        raise FinThesisError("Choose an AWS login that is set up on this computer.")
    code, out, error = await _run(
        [
            *AWS,
            "--profile",
            ctx.login,
            "--region",
            "ap-northeast-1",
            "--output",
            "json",
            "s3api",
            *words,
            "--request-payer",
            "requester",
        ]
    )
    if code:
        said = " ".join(error.decode(errors="replace").split())[-200:]
        if any(w in said for w in ("AccessDenied", "Token", "credentials", "Signature", "expired")):
            raise _Refused(f"Amazon refused this login. {said}")
        raise FinThesisError(f"Amazon said: {said or 'the request failed'}")
    try:
        return json.loads(out or b"{}")
    except ValueError:
        raise FinThesisError("Amazon's answer could not be read.") from None


def _files(ctx: Context) -> Path:
    base.ignored(ctx, "hyperliquid")
    return ctx.downloads / "hyperliquid"


async def _list(
    ctx: Context, bucket: str, prefix: str, *, newest: date, folders: bool = False
) -> dict[str, list[Any]]:
    """Keys under a prefix with size and ETag. Kept, so it is paid for once."""
    name = prefix.strip("/").replace("/", "__")
    kept = _files(ctx) / ".lists" / f"{name}{'.folders' if folders else ''}.json"
    if not ctx.refresh:
        try:
            return json.loads(kept.read_text())
        except (OSError, ValueError):
            pass
    words = ["list-objects-v2", "--bucket", bucket, "--prefix", prefix]
    said = await _aws(ctx, *words, *(["--delimiter", "/"] if folders else []))
    try:
        if folders:
            found: dict[str, list[Any]] = {
                str(p["Prefix"]): [0, ""] for p in said.get("CommonPrefixes", [])
            }
        else:
            found = {
                str(o["Key"]): [int(o["Size"]), str(o.get("ETag", "")).strip('"')]
                for o in said.get("Contents", [])
            }
    except (KeyError, TypeError, ValueError, AttributeError):
        raise FinThesisError("Amazon's list could not be read.") from None
    # An empty answer for recent days can change with the next upload.
    if found or newest < ctx.now() - timedelta(days=60):
        base.write_atomic(kept, json.dumps(found).encode())
    return found


def _safe(key: str) -> bool:
    return all(part not in ("", ".", "..") and "\\" not in part for part in key.split("/"))


async def _day(ctx: Context, data: str, symbol: str, day: date) -> tuple[str, dict[str, list[Any]]]:
    """The bucket and the files that answer for one day of one coin."""
    stamp = f"{day:%Y%m%d}"
    if data == "order-book":
        listed = await _list(ctx, _ARCHIVE, f"market_data/{stamp}/", newest=day)
        tail = f"/l2Book/{symbol}.lz4"
        return _ARCHIVE, {k: v for k, v in listed.items() if k.endswith(tail) and _safe(k)}
    if data == "trades":
        # The layout under the folder is not documented, so it is read, not assumed.
        folders = await _list(ctx, _NODE, _FILLS, newest=ctx.now(), folders=True)
        found: dict[str, list[Any]] = {}
        for folder in folders:
            listed = await _list(ctx, _NODE, f"{folder}{stamp}/", newest=day)
            found.update({k: v for k, v in listed.items() if k.endswith(".lz4") and _safe(k)})
        return _NODE, found
    listed = await _list(ctx, _ARCHIVE, f"asset_ctxs/{day:%Y%m}", newest=day)
    key = f"asset_ctxs/{stamp}.csv.lz4"
    return _ARCHIVE, {key: listed[key]} if key in listed else {}


def _span(data: str, day: date, key: str) -> tuple[int, int]:
    """An order book file is one hour; the others a day or a part of it."""
    hour = key.split("/")[2] if data == "order-book" else ""
    if not hour.isdigit() or int(hour) > 23:
        return base.start_of(day), base.end_of(day)
    start = base.start_of(day) + int(hour) * 3_600_000_000_000
    return start, start + 3_600_000_000_000 - 1


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    """The coins Hyperliquid lists. This is its free public method, not Amazon."""
    async with Web(ctx, INFO.name, 1.0) as web:
        response = await web.post(API, json={"type": "meta"})
    try:
        names = [str(coin["name"]) for coin in json.loads(response.content)["universe"]]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("Hyperliquid's list of coins could not be read.") from None
    return [
        SourceMarket(symbol=n, label=n, type="perpetual", base=n, quote="USDC")
        for n in names
        if _safe(n) and "/" not in n
    ]


def _held(ctx: Context, name: str) -> set[str]:
    return {str(f["key"]) for f in engine.held_files(ctx.data, name) if f.get("key")}


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    first, last = base.over(ctx, first, last)
    wanted = base.days(first, last)
    fetch: dict[str, int] = {}
    here = set(wanted)
    absent: set[date] = set()
    for target in targets:
        held = _held(ctx, target.dataset(data))
        for day in wanted:
            _, listed = await _day(ctx, data, target.symbol, day)
            if not listed:
                absent.add(day)
            if not listed or not set(listed) <= held:
                here.discard(day)
            for key, (size, _) in listed.items():
                on_disk = (_files(ctx) / key).is_file()
                if ctx.refresh or (key not in held and not on_disk):
                    fetch[key] = size
    notes = [_FREE]
    if absent:
        notes.append(f"{engine.said(sorted(absent))}: Amazon lists no file.")
    return SourcePlan(
        symbols=[t.symbol for t in targets],
        first=first,
        last=last,
        files=len(fetch),
        bytes=sum(fetch.values()) if fetch else None,
        days_here=len(here),
        days_wanted=len(wanted),
        notes=notes,
    )


async def _fetch(ctx: Context, bucket: str, key: str, size: int, etag: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.parent / f".{uuid.uuid4().hex}.part"
    try:
        if shutil.disk_usage(path.parent).free < size + 100 * 1024**2:
            raise OSError("There is not enough free space for this file.")
        await _aws(ctx, "get-object", "--bucket", bucket, "--key", key, str(partial))
        if not partial.is_file() or partial.stat().st_size != size:
            raise FinThesisError("The file did not arrive whole.")
        # A plain ETag is the file's MD5; one with a dash is made of parts.
        if etag and "-" not in etag:
            with partial.open("rb") as handle:
                found = hashlib.file_digest(handle, lambda: hashlib.md5(usedforsecurity=False))
            if found.hexdigest() != etag:
                raise FinThesisError("It does not match the source's checksum.")
        with partial.open("rb") as handle:
            if handle.read(4) != b"\x04\x22\x4d\x18":
                raise FinThesisError("It is not an LZ4 file.")
        base.place(partial, path, base.fingerprint(partial))
    finally:
        partial.unlink(missing_ok=True)


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    progress = ctx.progress
    first, last = base.over(ctx, first, last)
    name = target.dataset(data)
    progress.dataset = name
    wanted = base.days(first, last)
    held = _held(ctx, name)
    added: list[dict[str, object]] = []
    failed: list[str] = []
    absent: list[date] = []
    complete = 0
    missing_files = total_files = 0
    try:
        for day in wanted:
            ctx.check()
            progress.message = f"{target.symbol} {day}"
            bucket, listed = await _day(ctx, data, target.symbol, day)
            if not listed:
                absent.append(day)
                continue
            total_files += len(listed)
            got = 0
            for key, (size, etag) in sorted(listed.items()):
                ctx.check()
                if key in held and not ctx.refresh:
                    got += 1
                    continue
                path = _files(ctx) / key
                if ctx.refresh or not path.is_file() or path.stat().st_size != size:
                    progress.files += 1
                    try:
                        await _fetch(ctx, bucket, key, size, etag, path)
                    except _Refused:
                        raise
                    except (OSError, FinThesisError) as error:
                        failed.append(f"{day}: {engine.why(error)}")
                        missing_files += 1
                        # Each try costs money, so stop early.
                        if isinstance(error, OSError) or len(failed) >= 2:
                            raise base.missed(failed, missing_files, total_files) from None
                        continue
                    progress.done += 1
                    progress.bytes += size
                start, end = _span(data, day, key)
                added.append(
                    base.entry(
                        path,
                        key,
                        start,
                        end,
                        f"s3://{bucket}/{key}",
                        source_etag=etag or None,
                    )
                )
                got += 1
            complete += got == len(listed)
            progress.days = complete
    finally:
        base.keep_files(
            ctx,
            target,
            data,
            name,
            added,
            terms=TERMS,
            holds="Hyperliquid's LZ4 files, unchanged.",
        )
    progress.days, progress.days_wanted = complete, len(wanted)
    if failed:
        raise base.missed(failed, missing_files, total_files)
    notes = [f"{engine.said(absent)}: Amazon lists no file."] if absent else []
    progress.message = " ".join([f"{complete} of {len(wanted)} days.", *notes])
