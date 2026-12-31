"""Binance's public files, invented, for browser tests. Every other source is away.

Each request is a line in ``asked.txt`` of the temporary home, so that a test can say
that nobody was asked. A HEAD answers with the size of a real busy day.
"""

import asyncio
import csv
import hashlib
import io
import math
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx

from forge.studio import get_data

DAYS = 70
MONTHLY = {"fundingRate"}
SIZES = {"trades": 70_000_000, "klines": 58_000, "bookTicker": 1_900_000_000}


def moment(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


def rows(kind: str, day: date) -> list[list[object]]:
    start = moment(day)
    price = 60_000 + 40 * (day.toordinal() % 97) + 900 * math.sin(day.toordinal())
    if kind == "klines":
        found = []
        for minute in range(1440):
            at, opened = start + minute * 60_000, price
            price += 25 * math.sin(minute * 1.7 + day.toordinal())
            found.append(
                [
                    *(at, f"{opened:.2f}", f"{max(opened, price) + 5:.2f}"),
                    *(f"{min(opened, price) - 5:.2f}", f"{price:.2f}", "3.5"),
                    *(at + 59_999, f"{price * 3.5:.2f}", 40, "1.7", "1", "0"),
                ]
            )
        return found
    if kind == "fundingRate":
        return [[start + n * 8 * 3_600_000, 8, "0.0001"] for n in range(84)]
    return [
        [n, f"{price:.2f}", "0.1", f"{price * 0.1:.3f}", start + n, "true"] for n in range(20)
    ]


def file(kind: str, name: str) -> bytes:
    stem = name.removesuffix(".zip")
    text = stem[-7:] + "-01" if kind in MONTHLY else stem[-10:]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows(kind, date.fromisoformat(text)))
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(stem + ".csv"), out.getvalue())
    return packed.getvalue()


def listed(prefix: str) -> list[str]:
    """The names in a folder such as ``…/daily/klines/BTCUSDT/1m/``."""
    parts = prefix.strip("/").split("/")
    kind, symbol, *step = parts[parts.index("daily" if "daily" in parts else "monthly") + 1 :]
    today = datetime.now(UTC).date()
    days = [today - timedelta(days=n) for n in range(DAYS, 0, -1)]
    if kind in MONTHLY:
        whole = sorted({f"{day:%Y-%m}" for day in days} - {f"{today:%Y-%m}"})
        return [f"{symbol}-{kind}-{month}.zip" for month in whole]
    return [f"{symbol}-{step[0] if step else kind}-{day}.zip" for day in days]


async def answer(request: httpx.Request) -> httpx.Response:
    with (Path.home() / "asked.txt").open("a") as asked:
        asked.write(f"{request.method} {request.url}\n")
    if "binance" not in request.url.host and "s3-ap-northeast-1" not in request.url.host:
        await asyncio.sleep(1.5)
        raise httpx.ConnectError("away", request=request)
    if "s3-ap-northeast-1" in request.url.host:
        prefix = request.url.params["prefix"]
        kind = next((k for k in (*SIZES, *MONTHLY) if f"/{k}/" in prefix), "")
        after = request.url.params.get("marker", "").rsplit("/", 1)[-1]
        folder = prefix[: prefix.rindex("/") + 1]
        names = [n for n in listed(folder) if n > after] if kind else []
        entries = "".join(
            f"<Contents><Key>{folder}{n}</Key>"
            f'<ETag>"{hashlib.md5(file(kind, n)).hexdigest()}"</ETag></Contents>'
            for n in names
        )
        return httpx.Response(
            200,
            text='<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f"<IsTruncated>false</IsTruncated>{entries}</ListBucketResult>",
        )
    name = request.url.path.rsplit("/", 1)[-1]
    kind = next(k for k in (*SIZES, *MONTHLY) if f"/{k}/" in request.url.path)
    if request.method == "HEAD":
        size = str(SIZES.get(kind, 900))
        return httpx.Response(200, headers={"content-length": size})
    body = file(kind, name.removesuffix(".CHECKSUM"))
    if name.endswith(".CHECKSUM"):
        return httpx.Response(200, text=f"{hashlib.sha256(body).hexdigest()}  x")
    size = {"content-length": str(len(body))}
    return httpx.Response(200, headers=size, stream=httpx.ByteStream(body))


def install() -> None:
    real = get_data.queue

    def invented(*args: object) -> object:
        queue = real(*args)  # pyright: ignore[reportArgumentType]
        queue.transport = httpx.MockTransport(answer)
        return queue

    get_data.queue = invented  # pyright: ignore[reportAttributeAccessIssue]
