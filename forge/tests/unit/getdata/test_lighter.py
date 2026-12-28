"""Lighter with an invented bucket and market list. Nothing leaves this computer."""

import asyncio
import base64
import errno
import hashlib
import io
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as parquet
import pytest

from forge.getdata import engine, notebook
from forge.getdata.more import base, lighter
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .more_sources import context, job, paths_of, queue, run

FIRST, SECOND = date(2026, 3, 1), date(2026, 3, 2)


def market(symbol: str, number: int) -> SourceTarget:
    return SourceTarget(
        source="lighter",
        venue="core",
        type="perpetual",
        symbol=symbol,
        base=symbol,
        number=number,
        price_step="0.001",
        size_step="0.001",
    )


SOL, ETH = market("SOL", 2), market("ETH", 0)
NAME = "lighter/core/sol/trades"


def trades(day: date, price: int = 214683) -> bytes:
    start = base.start_of(day) // 1_000_000
    table = pa.table(
        {
            "market_id": pa.array([2, 0, 2], pa.int16()),
            "timestamp": [start + 1, start + 2, start + 3],
            "size": [1398, 5, 1000],
            "price": [price, 3_000_000, price + 1],
        }
    )
    out = io.BytesIO()
    parquet.write_table(table, out)
    return out.getvalue()


class Bucket:
    def __init__(self, *days: date) -> None:
        self.files = {d: trades(d) for d in days}
        self.got: list[date] = []
        self.listed = 0
        self.checksum: str | None = None
        self.answer: list[httpx.Response] = []
        self.listing: str | None = None
        self.offline = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.offline:
            raise httpx.ConnectError("offline", request=request)
        url = request.url
        if url.path.endswith("/orderBooks"):
            assert url.host == "mainnet.zklighter.elliot.ai"
            books = [
                ("SOL", 2, "perp"),
                ("ETH", 0, "perp"),
                ("ETH/USDC", 2048, "spot"),
                ("X", 9, "binary_options"),
            ]
            return httpx.Response(
                200,
                json={
                    "order_books": [
                        {
                            "symbol": s,
                            "market_id": n,
                            "market_type": t,
                            "supported_price_decimals": 3,
                            "supported_size_decimals": 3,
                        }
                        for s, n, t in books
                    ]
                },
            )
        if url.path == "/":
            self.listed += 1
            prefix = url.params["prefix"]
            entries = "".join(
                f"<Contents><Key>{prefix}date={d}/trades.parquet</Key>"
                f'<ETag>"{hashlib.md5(body).hexdigest()}"</ETag><Size>{len(body)}</Size></Contents>'
                for d, body in sorted(self.files.items())
            )
            return httpx.Response(
                200,
                text=self.listing
                or f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{entries}'
                "</ListBucketResult>",
            )
        day = date.fromisoformat(url.path.split("date=")[1][:10])
        assert request.headers["x-amz-checksum-mode"] == "ENABLED"
        self.got.append(day)
        if self.answer:
            return self.answer.pop(0)
        body = self.files[day]
        theirs = self.checksum or base64.b64encode(hashlib.sha256(body).digest()).decode()
        return httpx.Response(
            200,
            headers={"content-length": str(len(body)), "x-amz-checksum-sha256": theirs},
            stream=httpx.ByteStream(body),
        )


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lighter, "PACE", 1000.0)


def ctx_for(root: Path, bucket: Bucket, **more: object) -> base.Context:
    return context(root, httpx.MockTransport(bucket), **more)


def test_the_list_names_markets_and_their_steps(tmp_path: Path) -> None:
    found = asyncio.run(lighter.markets(ctx_for(tmp_path, Bucket()), "core", "trades"))
    assert [(m.symbol, m.number, m.type) for m in found] == [
        ("SOL", 2, "perpetual"),
        ("ETH", 0, "perpetual"),
        ("ETH/USDC", 2048, "spot"),
    ]
    assert found[0].price_step == "0.001" and found[2].quote == "USDC"
    only = asyncio.run(lighter.markets(ctx_for(tmp_path, Bucket()), "core", "open-interest"))
    assert [m.symbol for m in only] == ["SOL", "ETH"]


def test_two_markets_share_one_download_and_one_file(tmp_path: Path) -> None:
    bucket = Bucket(FIRST, SECOND)
    ctx = ctx_for(tmp_path, bucket)
    run(ctx, SOL, "trades", FIRST, SECOND)
    assert bucket.got == [FIRST, SECOND]
    run(ctx, ETH, "trades", FIRST, SECOND)
    assert bucket.got == [FIRST, SECOND]  # Nothing is downloaded twice.
    eth = "lighter/core/eth/trades"
    shared = paths_of(ctx, NAME)
    assert shared == paths_of(ctx, eth)
    assert shared[0].read_bytes() == bucket.files[FIRST]
    held = engine.held_files(ctx.data, NAME)
    assert (
        str(held[0]["source_checksum"])
        == "sha256:" + hashlib.sha256(bucket.files[FIRST]).hexdigest()
    )
    # Deleted only when no market uses it.
    ctx.data.delete(NAME, "raw", ctx.data_root)
    assert all(path.is_file() for path in shared)
    ctx.data.delete(eth, "raw", ctx.data_root)
    assert not any(path.exists() for path in shared)


def test_the_plan_gives_the_size_before_anything_is_downloaded(tmp_path: Path) -> None:
    bucket = Bucket(FIRST, SECOND)
    ctx = ctx_for(tmp_path, bucket)
    said = asyncio.run(lighter.plan(ctx, [SOL, ETH], "trades", FIRST, date(2026, 3, 3)))
    assert said.files == 2 and said.bytes == sum(map(len, bucket.files.values()))
    assert said.days_wanted == 3 and "3 Mar" in " ".join(said.notes) and not bucket.got


def test_a_day_without_a_file_is_remembered(tmp_path: Path) -> None:
    bucket = Bucket(FIRST)
    ctx = ctx_for(tmp_path, bucket)
    progress = run(ctx, SOL, "trades", FIRST, SECOND)
    assert progress.message.startswith("1 of 2 days.") and "published no file" in progress.message
    listed = bucket.listed
    run(ctx, SOL, "trades", FIRST, SECOND)
    assert bucket.listed == listed and bucket.got == [FIRST]


def test_a_large_download_asks_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(base, "BIG", 10)
    bucket = Bucket(FIRST)
    ctx = ctx_for(tmp_path, bucket)
    with pytest.raises(engine.TooBig):
        run(ctx, SOL, "trades", FIRST, FIRST)
    assert not bucket.got


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda b: setattr(b, "checksum", base64.b64encode(bytes(32)).decode()), "checksum"),
        (lambda b: b.answer.append(httpx.Response(200, stream=httpx.ByteStream(b"PAR1"))), "size"),
        (lambda b: b.answer.append(httpx.Response(500)), "HTTP 500"),
    ],
)
def test_a_bad_file_is_not_kept(tmp_path: Path, change: object, said: str) -> None:
    bucket = Bucket(FIRST)
    change(bucket)  # pyright: ignore
    ctx = ctx_for(tmp_path, bucket)
    with pytest.raises(FinThesisError, match=said):
        run(ctx, SOL, "trades", FIRST, FIRST)
    assert not engine.held_files(ctx.data, NAME)
    assert not list((ctx.downloads / "lighter/_days/core/trades").glob("*.parquet*"))


def test_offline_a_changed_list_and_a_full_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bucket = Bucket(FIRST, SECOND)
    ctx = ctx_for(tmp_path, bucket)
    bucket.offline = True
    with pytest.raises(httpx.ConnectError):
        run(ctx, SOL, "trades", FIRST, SECOND)
    bucket.offline = False
    bucket.listing = "<html>changed</html>"
    with pytest.raises(FinThesisError, match="could not be read"):
        run(ctx, SOL, "trades", FIRST, SECOND)
    bucket.listing = None

    def full(*_: object) -> Path:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(base, "place", full)
    with pytest.raises(FinThesisError, match="No space left"):
        run(ctx, SOL, "trades", FIRST, SECOND)
    assert bucket.got == [FIRST]


def test_stop_then_continue(tmp_path: Path) -> None:
    bucket = Bucket(FIRST, SECOND)
    ctx = ctx_for(tmp_path, bucket)
    ctx.stopped = lambda: len(bucket.got) >= 2
    with pytest.raises(engine.Stopped):
        run(ctx, SOL, "trades", FIRST, SECOND)
    assert len(paths_of(ctx, NAME)) == 1
    ctx.stopped = lambda: False
    run(ctx, SOL, "trades", FIRST, SECOND)
    assert bucket.got == [FIRST, SECOND, SECOND] and len(paths_of(ctx, NAME)) == 2


def test_a_corrected_day_is_fetched_only_when_asked(tmp_path: Path) -> None:
    bucket = Bucket(FIRST)
    ctx = ctx_for(tmp_path, bucket)
    run(ctx, SOL, "trades", FIRST, FIRST)
    (old,) = paths_of(ctx, NAME)
    bucket.files[FIRST] = trades(FIRST, 999)
    run(ctx, SOL, "trades", FIRST, FIRST)
    assert bucket.got == [FIRST]
    ctx.refresh = True
    run(ctx, SOL, "trades", FIRST, FIRST)
    (new,) = paths_of(ctx, NAME)
    assert new != old and old.is_file()


def test_the_queue_and_a_notebook_that_reads_one_market(tmp_path: Path) -> None:
    bucket = Bucket(FIRST)
    ctx = ctx_for(tmp_path, bucket)
    downloads = queue(ctx)
    downloads.add(job(SOL, "trades", FIRST, FIRST))
    downloads.wait()
    assert downloads.jobs()[0].state == "done", downloads.jobs()[0].message
    text = notebook.content(
        "marimo", [notebook.Source(SOL, ctx.data.folder("raw", NAME), FIRST, FIRST, "trades")]
    )
    path = tmp_path / "n.py"
    path.write_text(text)
    check = (
        "import runpy\n"
        f"frame = runpy.run_path({str(path)!r})['app'].run()[1]['trades_1']\n"
        "assert frame['market_id'].to_list() == [2, 2]\n"
        "assert frame['price_scaled'].to_list() == [214.683, 214.684]\n"
        "assert round(frame['size_scaled'][0], 9) == 1.398 and frame['price'][0] == 214683\n"
    )
    subprocess.run([sys.executable, "-c", check], check=True)


def test_too_many_requests_waits_and_goes_on(tmp_path: Path) -> None:
    bucket = Bucket(FIRST)
    bucket.answer.append(httpx.Response(429, headers={"retry-after": "0"}))
    ctx = ctx_for(tmp_path, bucket)
    run(ctx, SOL, "trades", FIRST, FIRST)
    assert bucket.got == [FIRST, FIRST] and len(paths_of(ctx, NAME)) == 1
