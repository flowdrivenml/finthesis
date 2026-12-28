"""The download queue, and which symbol each source gets."""

import asyncio
from datetime import date
from pathlib import Path

import httpx
import pytest

from forge.getdata import catalogue, engine
from forge.getdata.jobs import GetJob, GetPart, Queue
from forge.instruments.browse import Saved
from forge.studio.get_data import instruments
from forge.tests.unit.instruments.exchange_answers import NOW, run

from .test_engine import FAST, SPOT, TODAY, Binance, no_waiting, workspace

__all__ = ["no_waiting"]


def job(**more: object) -> GetJob:
    values: dict[str, object] = {
        "source": "binance",
        "parts": [GetPart(target=SPOT, kind="trades")],
        "first": date(2026, 3, 1),
        "last": date(2026, 3, 2),
        **more,
    }
    return GetJob.model_validate(values)


def queue(root: Path, source: Binance, **more: object) -> Queue:
    data, data_root = workspace(root) if not (root / "forge").exists() else (None, root / "data")
    from forge.datastore.store import Store
    from forge.shared.paths import ProjectPaths

    store = data or Store(ProjectPaths(root, data_root), testing=True)
    return Queue(
        data_root,
        lambda: store,
        transport=httpx.MockTransport(source),
        today=TODAY,
        settings=FAST,
        **more,  # pyright: ignore[reportArgumentType]
    )


def test_a_download_finishes_and_makes_its_notebook(tmp_path: Path) -> None:
    made: list[str] = []

    def make(finished: GetJob) -> str:
        made.append(finished.id)
        return "n.py"

    downloads = queue(tmp_path, Binance([1, 2]), notebook=make)
    downloads.add(job(then="notebook", project="p"))
    downloads.wait()
    (done,) = downloads.jobs()
    assert (done.state, done.done, done.notebook, done.parts[0].days) == ("done", 2, "n.py", 2)
    assert made == [done.id] and not downloads.busy()


def test_after_a_restart_an_unfinished_download_can_continue(tmp_path: Path) -> None:
    source = Binance([1, 2])
    first = queue(tmp_path, source)
    first.shutdown()  # Closed before the worker began.
    first.add(job())
    first.wait()
    again = queue(tmp_path, source)
    (waiting,) = again.jobs()
    assert waiting.state == "stopped" and "Continue" in waiting.message
    assert not source.asked  # Nothing starts by itself.
    again.resume(waiting.id)
    again.wait()
    assert again.jobs()[0].state == "done"


def test_one_failed_instrument_does_not_stop_the_others(tmp_path: Path) -> None:
    source = Binance([1])
    source.wrong.add("ABCUSDT-trades-2026-03-01.zip")
    other = SPOT.model_copy(update={"symbol": "XYZUSDT"})
    source.put(1, "5", "XYZUSDT")
    downloads = queue(tmp_path, source)
    downloads.add(
        job(parts=[GetPart(target=SPOT, kind="trades"), GetPart(target=other, kind="trades")])
    )
    downloads.wait()
    (ended,) = downloads.jobs()
    assert [part.state for part in ended.parts] == ["failed", "done"]
    assert ended.state == "failed" and "checksum" in ended.message


def test_a_big_download_waits_for_a_yes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "BIG", 1)
    downloads = queue(tmp_path, Binance([1]))
    downloads.add(job())
    downloads.wait()
    (asked,) = downloads.jobs()
    assert asked.state == "confirm" and asked.size > 1
    downloads.resume(asked.id, confirmed=True)
    downloads.wait()
    assert downloads.jobs()[0].state == "done"


def test_each_source_gets_its_own_symbol_from_the_list(tmp_path: Path) -> None:
    asyncio.run(run(tmp_path, "binance", "bybit", "okx", "bitget", "gateio", now=NOW))
    saved = Saved(tmp_path).snapshot()
    found = instruments(saved, "btc/usdt perpetual", [])
    usual = found[0]
    assert usual.label == "BTC/USDT perpetual"
    assert usual.targets["okx"].symbol == "BTC-USDT-SWAP"
    assert usual.targets["gateio"].symbol == "BTC_USDT"
    assert usual.targets["bybit"].category == "linear"
    # A chosen instrument is returned even when the search says something else.
    assert usual.id in [one.id for one in instruments(saved, "eth", [usual.id])]
    assert instruments(saved, "", []) == []


def test_every_offered_source_is_one_we_can_fetch() -> None:
    for kind in catalogue.load().kinds:
        for source in kind.sources:
            markets = (source.spot, source.perpetual, source.future, source.option, source.stock)
            fetched = any(markets)
            # Fetched here, or a page of the adapters program; never both.
            assert source.name and fetched != bool(source.adapter)
