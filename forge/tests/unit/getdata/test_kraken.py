"""Kraken with invented ZIPs and answers. Nothing leaves this computer."""

import asyncio
import errno
import gzip
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

from forge.getdata import engine, notebook
from forge.getdata.more import base, kraken
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .kraken_fake import Kraken, csv
from .more_sources import context, job, paths_of, queue, run

XBT = SourceTarget(source="kraken", venue="spot", type="spot", symbol="XBTUSD", base="XBT")
NAME = "kraken/spot/xbtusd/trades"
OLD, NEW, API = date(2025, 12, 30), date(2026, 1, 1), date(2026, 4, 1)


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kraken, "PACE", 1000.0)

    async def now(_: float) -> None:
        return None

    monkeypatch.setattr(kraken.asyncio, "sleep", now)


def ctx_for(root: Path, fake: Kraken, **more: object) -> base.Context:
    return context(root, httpx.MockTransport(fake), today=date(2026, 12, 28), **more)


def test_the_list_comes_from_kraken_with_old_names_explained(tmp_path: Path) -> None:
    found = asyncio.run(kraken.markets(ctx_for(tmp_path, Kraken()), "spot", "trades"))
    assert [(m.symbol, m.label, m.quote) for m in found] == [
        ("ETHUSD", "ETHUSD", None),
        ("XBTUSD", "XBTUSD (BTC)", "USD"),
        ("ZZZ", "ZZZ", None),
    ]


def test_one_pair_is_read_from_a_split_zip(tmp_path: Path) -> None:
    fake = Kraken()
    ctx = ctx_for(tmp_path, fake)
    run(ctx, XBT, "trades", OLD, NEW)
    (path,) = paths_of(ctx, NAME)
    assert path.name == "full_2026-03-31.csv.gz"
    assert gzip.decompress(path.read_bytes()).decode() == csv(
        [date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 1)]
    )
    # Far less than the archive was read: the other pair's file stays where it is.
    read = sum(end - start + 1 for _, start, end in fake.ranges)
    total = sum(len(v) for n, v in fake.files.items() if ".part" in n)
    assert read < total * 0.75
    # The same days again need nothing, and ask nothing.
    before = len(fake.ranges)
    assert run(ctx, XBT, "trades", OLD, NEW).message == "You already have this."
    assert len(fake.ranges) == before


def test_a_quarter_has_its_own_smaller_file(tmp_path: Path) -> None:
    ctx = ctx_for(tmp_path, Kraken())
    said = asyncio.run(kraken.plan(ctx, [XBT], "trades", NEW, date(2026, 3, 31)))
    assert said.files == 1 and said.bytes and said.seconds is None
    run(ctx, XBT, "trades", NEW, date(2026, 3, 31))
    (path,) = paths_of(ctx, NAME)
    assert path.name == "2026Q1.csv.gz"


def test_newer_days_are_paged_and_kept_as_sent(tmp_path: Path) -> None:
    fake = Kraken()
    ctx = ctx_for(tmp_path, fake)
    said = asyncio.run(kraken.plan(ctx, [XBT], "trades", API, API))
    assert said.seconds and "newer than" in " ".join(said.notes)
    run(ctx, XBT, "trades", API, API)
    (path,) = paths_of(ctx, NAME)
    assert path.name == "2026-04-01.jsonl" and len(path.read_text().splitlines()) == 2
    assert len(fake.asked) == 2


def test_a_notebook_reads_each_trade_once(tmp_path: Path) -> None:
    ctx = ctx_for(tmp_path, Kraken())
    downloads = queue(ctx, today=date(2026, 12, 28))
    downloads.add(job(XBT, "trades", date(2026, 3, 31), API))
    downloads.wait()
    assert downloads.jobs()[0].state == "done", downloads.jobs()[0].message
    folder = ctx.data.folder("raw", NAME)
    for day, ids in ((date(2026, 3, 31), [4]), (API, [900, 901])):
        text = notebook.content("marimo", [notebook.Source(XBT, folder, day, day, "trades")])
        path = tmp_path / f"n{day}.py"
        path.write_text(text)
        check = (
            "import runpy\n"
            f"frame = runpy.run_path({str(path)!r})['app'].run()[1]['trades_1']\n"
            f"assert frame['trade_id'].to_list() == {ids}, frame\n"
            "assert frame['price'].dtype.is_float() and str(frame['time'].dtype).endswith(\"'UTC')\")\n"
        )
        subprocess.run([sys.executable, "-c", check], check=True)


def test_a_pair_that_did_not_trade_is_remembered(tmp_path: Path) -> None:
    fake = Kraken()
    ctx = ctx_for(tmp_path, fake)
    eth = XBT.model_copy(update={"symbol": "ETHUSD", "base": "ETH"})
    progress = run(ctx, eth, "trades", NEW, date(2026, 3, 31))
    assert "no ETHUSD trades" in progress.message
    before = len(fake.ranges)
    run(ctx, eth, "trades", NEW, date(2026, 3, 31))
    assert len(fake.ranges) == before


def test_busy_is_waited_out(tmp_path: Path) -> None:
    fake = Kraken()
    fake.busy = 2
    ctx = ctx_for(tmp_path, fake)
    run(ctx, XBT, "trades", API, API)
    assert len(fake.asked) == 4 and len(paths_of(ctx, NAME)) == 1


def test_bad_bytes_a_server_without_parts_and_offline(tmp_path: Path) -> None:
    fake = Kraken()
    ctx = ctx_for(tmp_path, fake)
    fake.offline = True
    with pytest.raises(httpx.ConnectError):
        run(ctx, XBT, "trades", OLD, OLD)
    fake.offline, fake.ignore_range = False, True
    with pytest.raises(FinThesisError, match="part of a file"):
        run(ctx, XBT, "trades", OLD, OLD)
    fake.ignore_range, fake.spoil = False, True
    with pytest.raises(FinThesisError, match="checksum"):
        run(ctx, XBT, "trades", OLD, OLD)
    assert not engine.held_files(ctx.data, NAME)
    assert not list((ctx.downloads / "kraken").rglob("*.csv.gz"))
    assert not list((ctx.downloads / "kraken").rglob("*.part"))
    fake.spoil = False
    run(ctx, XBT, "trades", OLD, OLD)
    assert len(paths_of(ctx, NAME)) == 1


def test_a_changed_table_of_contents(tmp_path: Path) -> None:
    fake = Kraken()
    fake.files["Kraken_Trades_Full.zip.part01"] = b"not a zip any more" * 20
    with pytest.raises(FinThesisError, match="format may have changed"):
        run(ctx_for(tmp_path, fake), XBT, "trades", OLD, OLD)


def test_full_disk_stop_and_a_large_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = ctx_for(tmp_path, Kraken())
    monkeypatch.setattr(base, "BIG", 10)
    with pytest.raises(engine.TooBig):
        run(ctx, XBT, "trades", OLD, OLD)
    monkeypatch.undo()
    monkeypatch.setattr(kraken, "PACE", 1000.0)

    def full(*_: object) -> Path:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(base, "place", full)
    with pytest.raises(OSError, match="No space left"):
        run(ctx, XBT, "trades", OLD, OLD)
    assert not list((ctx.downloads / "kraken").rglob("*.part"))
    monkeypatch.undo()
    monkeypatch.setattr(kraken, "PACE", 1000.0)
    ctx.stopped = lambda: True
    with pytest.raises(engine.Stopped):
        run(ctx, XBT, "trades", OLD, OLD)
    ctx.stopped = lambda: False
    run(ctx, XBT, "trades", OLD, OLD)
    assert len(paths_of(ctx, NAME)) == 1
