"""Hyperliquid with a pretend ``aws``. Nothing is ever sent to Amazon."""

import asyncio
import errno
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pyarrow as pa
import pytest

from forge.getdata import engine, notebook
from forge.getdata.more import base, hyperliquid
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .more_sources import context, job, paths_of, queue, run

DAY, NEXT = date(2026, 3, 1), date(2026, 3, 2)
ARCHIVE, NODE = "hyperliquid-archive", "hl-mainnet-node-data"


def coin(symbol: str) -> SourceTarget:
    return SourceTarget(
        source="hyperliquid", venue="perps", type="perpetual", symbol=symbol, base=symbol
    )


SOL, ETH = coin("SOL"), coin("ETH")
BOOK = "hyperliquid/perps/sol/order-book"


def lz4(text: str) -> bytes:
    sink = pa.BufferOutputStream()
    with pa.CompressedOutputStream(sink, "lz4") as out:
        out.write(text.encode())
    return sink.getvalue().to_pybytes()


class Amazon:
    def __init__(self, root: Path) -> None:
        self.root = root
        for hour in (0, 9):
            for name in ("SOL", "ETH"):
                self.put(ARCHIVE, f"market_data/20260301/{hour}/l2Book/{name}.lz4", '{"a":1}\n')
        self.put(ARCHIVE, "asset_ctxs/20260301.csv.lz4", "coin,funding\nSOL,0.1\nETH,0.2\n")
        self.put(NODE, "node_fills_by_block/hourly/20260301/0.lz4", '{"b":2}\n')

    def put(self, bucket: str, key: str, text: str) -> None:
        path = self.root / "objects" / bucket / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(lz4(text))

    def mode(self, mode: str) -> None:
        (self.root / "mode").write_text(mode)

    def paid(self, what: str = "") -> list[str]:
        try:
            lines = (self.root / "paid.log").read_text().splitlines()
        except FileNotFoundError:
            return []
        return [line for line in lines if line.startswith(what)]


@pytest.fixture
def amazon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Amazon:
    monkeypatch.setenv("PRETEND_AWS", str(tmp_path / "amazon"))
    monkeypatch.setattr(
        hyperliquid, "AWS", [sys.executable, str(Path(__file__).with_name("aws_fake.py"))]
    )
    (tmp_path / "amazon").mkdir()
    return Amazon(tmp_path / "amazon")


def free(request: httpx.Request) -> httpx.Response:
    assert str(request.url) == "https://api.hyperliquid.xyz/info"
    return httpx.Response(200, json={"universe": [{"name": "SOL"}, {"name": "kPEPE"}]})


def ctx_for(root: Path, **more: object) -> base.Context:
    return context(root / "work", httpx.MockTransport(free), login="research", **more)


def test_the_list_of_coins_costs_nothing(tmp_path: Path, amazon: Amazon) -> None:
    found = asyncio.run(hyperliquid.markets(ctx_for(tmp_path), "perps", "order-book"))
    assert [m.symbol for m in found] == ["SOL", "kPEPE"] and not amazon.paid()
    assert asyncio.run(hyperliquid.logins()) == ["research"] and not amazon.paid()


def test_each_request_is_paid_once(tmp_path: Path, amazon: Amazon) -> None:
    ctx = ctx_for(tmp_path)
    said = asyncio.run(hyperliquid.plan(ctx, [SOL], "order-book", DAY, DAY))
    assert said.files == 2 and said.bytes and "free" in said.notes[0]
    assert len(amazon.paid("list-objects-v2")) == 1 and not amazon.paid("get-object")
    run(ctx, SOL, "order-book", DAY, DAY)
    assert len(amazon.paid("list-objects-v2")) == 1  # The plan's list is kept.
    assert len(amazon.paid("get-object")) == 2
    run(ctx, SOL, "order-book", DAY, DAY)
    assert len(amazon.paid()) == 3


def test_two_coins_share_the_day_file(tmp_path: Path, amazon: Amazon) -> None:
    ctx = ctx_for(tmp_path)
    run(ctx, SOL, "funding", DAY, DAY)
    run(ctx, ETH, "funding", DAY, DAY)
    assert len(amazon.paid("get-object")) == 1
    shared = paths_of(ctx, "hyperliquid/perps/sol/funding")
    assert shared == paths_of(ctx, "hyperliquid/perps/eth/funding")
    ctx.data.delete("hyperliquid/perps/sol/funding", "raw", ctx.data_root)
    assert shared[0].is_file()
    ctx.data.delete("hyperliquid/perps/eth/funding", "raw", ctx.data_root)
    assert not shared[0].exists()


def test_a_failure_is_not_tried_again_by_itself(tmp_path: Path, amazon: Amazon) -> None:
    ctx = ctx_for(tmp_path)
    for mode, said in (("short", "did not arrive whole"), ("changed", "checksum")):
        amazon.mode(mode)
        before = len(amazon.paid("get-object"))
        with pytest.raises(FinThesisError, match=said):
            run(ctx, SOL, "order-book", DAY, DAY)
        assert len(amazon.paid("get-object")) == before + 2  # Two files, once each.
    assert not engine.held_files(ctx.data, BOOK)
    assert not list((ctx.downloads / "hyperliquid").rglob("*.part"))


@pytest.mark.parametrize(
    ("mode", "said"), [("denied", "refused this login"), ("slow-down", "SlowDown")]
)
def test_amazon_saying_no(tmp_path: Path, amazon: Amazon, mode: str, said: str) -> None:
    amazon.mode(mode)
    with pytest.raises(FinThesisError, match=said):
        run(ctx_for(tmp_path), SOL, "order-book", DAY, DAY)
    assert len(amazon.paid()) == 1


def test_an_unknown_login_and_offline_send_nothing(
    tmp_path: Path, amazon: Amazon, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = ctx_for(tmp_path)
    ctx.login = "someone-else"
    with pytest.raises(FinThesisError, match="set up on this computer"):
        run(ctx, SOL, "order-book", DAY, DAY)
    ctx.login = "research"
    monkeypatch.setenv("FINTHESIS_OFFLINE", "1")
    with pytest.raises(FinThesisError, match="OFFLINE"):
        run(ctx, SOL, "order-book", DAY, DAY)
    monkeypatch.delenv("FINTHESIS_OFFLINE")
    monkeypatch.setattr(hyperliquid, "AWS", ["no-such-program"])
    with pytest.raises(FinThesisError, match="not installed"):
        run(ctx, SOL, "order-book", DAY, DAY)
    assert not amazon.paid()


def test_a_day_without_files(tmp_path: Path, amazon: Amazon) -> None:
    ctx = ctx_for(tmp_path, today=date(2026, 12, 28))
    progress = run(ctx, SOL, "order-book", DAY, NEXT)
    assert (
        progress.message.startswith("1 of 2 days.") and "Amazon lists no file" in progress.message
    )
    before = len(amazon.paid())
    run(ctx, SOL, "order-book", DAY, NEXT)
    assert len(amazon.paid()) == before


def test_stop_and_a_full_disk(
    tmp_path: Path, amazon: Amazon, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = ctx_for(tmp_path)
    ctx.stopped = lambda: len(amazon.paid("get-object")) >= 1
    with pytest.raises(engine.Stopped):
        run(ctx, SOL, "order-book", DAY, DAY)
    assert len(paths_of(ctx, BOOK)) == 1
    ctx.stopped = lambda: False

    def full(*_: object) -> Path:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(base, "place", full)
    with pytest.raises(FinThesisError, match="No space left"):
        run(ctx, SOL, "order-book", DAY, DAY)
    monkeypatch.undo()


def test_going_on_needs_a_new_yes(tmp_path: Path, amazon: Amazon) -> None:
    ctx = ctx_for(tmp_path)
    amazon.mode("slow-down")
    downloads = queue(ctx)
    downloads.add(job(SOL, "order-book", DAY, DAY, login="research", confirmed=True))
    downloads.wait()
    (done,) = downloads.jobs()
    assert done.state == "failed" and not done.confirmed and len(amazon.paid()) == 1
    amazon.mode("")
    asked = downloads.resume(done.id)
    assert asked.state == "confirm" and "charges you" in asked.message
    assert len(amazon.paid()) == 1
    downloads.resume(done.id, confirmed=True)
    downloads.wait()
    assert downloads.jobs()[0].state == "done", downloads.jobs()[0].message


@pytest.mark.parametrize(
    ("data", "check"),
    [
        ("order-book", "frame['a'].to_list() == [1]"),
        ("trades", "frame['b'].to_list() == [2]"),
        ("funding", "frame['coin'].to_list() == ['SOL']"),
    ],
)
def test_a_notebook_reads_the_files(tmp_path: Path, amazon: Amazon, data: str, check: str) -> None:
    ctx = ctx_for(tmp_path)
    run(ctx, SOL, data, DAY, DAY)
    folder = ctx.data.folder("raw", SOL.dataset(data))
    path = tmp_path / "n.py"
    path.write_text(notebook.content("marimo", [notebook.Source(SOL, folder, DAY, DAY, data)]))
    variable = f"{data.replace('-', '_')}_1"
    code = (
        "import runpy\n"
        f"frame = runpy.run_path({str(path)!r})['app'].run()[1]['{variable}']\n"
        f"assert {check}, frame\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
    # The one cell for a notebook that exists reads the same.
    cell, variable, _ = notebook.loader(notebook.Source(SOL, folder, DAY, DAY, data), "")
    code = f"{cell}\nframe = {variable}\nassert {check}, frame\n"
    subprocess.run([sys.executable, "-c", code], check=True)
