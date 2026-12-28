"""What is inside the files of My data, from the download to the summary. Invented sources."""

import gzip
import json
import os
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from forge.datastore import packages
from forge.startup.context import ApplicationContext
from forge.studio import my_data, my_inside
from forge.studio.my_dataset import One
from forge.studio.my_delete import Deleting, MyDelete, MyDeleteAsk
from forge.tests.integration.test_studio_my_dataset import TRADES, context, ended, got, one
from forge.tests.integration.test_studio_my_rows import put
from forge.tests.unit.getdata.test_engine import Binance, no_waiting

__all__ = ["context", "no_waiting"]

BARS = "raw/binance/linear/abcusdt/bars-1m"
DAY = 1_772_323_200_000  # 1 March 2026 in milliseconds.


def summary(mine: One, identity: str) -> my_inside.MyInside:
    return my_inside.summary(mine.reader.store(), mine.held(identity, "original"))


def files(mine: One, identity: str, start: int = 0) -> my_inside.MyFiles:
    return my_inside.files(mine.reader.store(), mine.held(identity, "original"), start)


def test_a_download_is_counted_once_by_itself(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[str] = []
    real = packages.count

    def count(path: Path, **more: Any) -> packages.Counted:
        read.append(path.name)
        return real(path, **more)

    monkeypatch.setattr(packages, "count", count)
    mine = one(context, httpx.MockTransport(Binance([1, 2, 3])))
    got(mine, "binance", "trades", 1, 2)
    assert ended(mine, TRADES, "count").state == "done"
    found = summary(mine, TRADES)
    assert (found.files, found.counted, found.rows, found.rowless) == (2, 2, "2", 0)
    assert found.opened and int(found.opened) > 0
    assert found.checked == "source" and "checksum" in found.checked_text
    assert found.missing is None  # Trades come when they come.
    assert found.memory == "Small. It opens in a second or two."
    # More days: only the new file is read. A restart keeps what was counted.
    got(mine, "binance", "trades", 3, 3)
    ended(mine, TRADES, "count")
    assert len(read) == len(set(read)) == 3
    again = one(context, httpx.MockTransport(Binance([])))
    assert summary(again, TRADES).rows == "3"
    again.count(TRADES)
    ended(again, TRADES, "count")
    assert len(read) == 3


def test_the_days_and_contents_of_each_file(context: ApplicationContext) -> None:
    mine = one(context, httpx.MockTransport(Binance([1, 2])))
    got(mine, "binance", "trades", 1, 2)
    ended(mine, TRADES, "count")
    found = files(mine, TRADES)
    assert [(f.first and f.first.day, f.rows, f.problem) for f in found.files] == [
        (1, "1", ""),
        (2, "1", ""),
    ]
    assert found.files[0].names == ["ABCUSDT-trades-2026-03-01.csv"]
    assert (found.total, found.more) == (2, None)


def bars(context: ApplicationContext, mine: One, days: dict[str, list[int]]) -> Path:
    """Whole days of minutes in a dataset as an older version left it, not counted."""
    folder = mine.reader.store().folder("raw", BARS.removeprefix("raw/"))
    folder.mkdir(parents=True)
    for day, minutes in days.items():
        start = DAY + (int(day[-2:]) - 1) * 86_400_000
        rows = "".join(f"{start + m * 60_000},1,1,1,1,1,1,1,1,1,1,0\n" for m in minutes)
        (folder / f"{day}.csv.gz").write_bytes(gzip.compress(rows.encode()))
    shared = {"base": "ABC", "quote": "USDT", "settle": "USDT"}
    market = {"id": "BINANCE:ABCUSDT-PERP.LINEAR", "symbol": "ABCUSDT", "instrument": "perpetual"}
    for day in days:
        (folder / f"{day}.csv").write_text("placeholder")
    put(mine.reader.store(), BARS.removeprefix("raw/"), *days, type="bars", market=market | shared)
    manifest = folder / "dataset.json"
    said = json.loads(manifest.read_text())
    for file in said["versions"][0]["files"]:
        path = Path(file["path"] + ".gz")
        Path(file["path"]).unlink()
        file |= {"path": str(path), "bytes": path.stat().st_size}
        file["mtime_ns"] = path.stat().st_mtime_ns
    manifest.write_text(json.dumps(said))
    return folder


def test_missing_minutes_are_only_claimed_after_looking(context: ApplicationContext) -> None:
    mine = one(context)
    every = list(range(1440))
    folder = bars(
        context, mine, {"2026-03-01": every, "2026-03-02": [m for m in every if m not in (5, 6)]}
    )
    # Old data waits: opening it counts nothing and claims nothing.
    before = summary(mine, BARS)
    assert (before.counted, before.rows, before.missing, before.checked) == (0, None, None, "not")
    assert not mine.works.of(BARS)
    mine.count(BARS)
    assert ended(mine, BARS, "count").state == "done"
    found = summary(mine, BARS)
    assert (found.rows, found.missing, len(found.gaps)) == ("2878", 2, 1)
    assert found.gaps[0].first == str((DAY + 86_400_000 + 5 * 60_000) * 10**6)
    assert "also when nobody trades" in found.missing_note
    assert found.checked == "opened" and "no checksum" in found.checked_text
    # A file that changed is not trusted any more, and is read again.
    path = folder / "2026-03-02.csv.gz"
    path.write_bytes((folder / "2026-03-01.csv.gz").read_bytes())
    os.utime(path, ns=(1, 1))
    assert (summary(mine, BARS).counted, summary(mine, BARS).missing) == (1, None)
    mine.count(BARS)
    ended(mine, BARS, "count")
    assert summary(mine, BARS).counted == 2


def test_counting_stops_and_goes_on_later(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = one(context)
    bars(context, mine, {f"2026-03-0{n}": [1] for n in range(1, 5)})
    reached = threading.Event()
    real = packages.count

    def slow(path: Path, **more: Any) -> packages.Counted:
        if "03" in path.name[-9:]:
            reached.set()
            while not more["stopped"]():
                pass
        return real(path, **more)

    monkeypatch.setattr(packages, "count", slow)
    mine.count(BARS)
    assert reached.wait(10)
    # It only reads, so it keeps nobody from restarting or deleting.
    assert not mine.works.running()
    mine.works.stop(BARS, "count")
    assert ended(mine, BARS, "count").state == "stopped"
    found = summary(mine, BARS)
    assert (found.counted, found.checked) == (2, "part")
    monkeypatch.setattr(packages, "count", real)
    mine.count(BARS)
    assert ended(mine, BARS, "count").state == "done"
    assert summary(mine, BARS).counted == 4


def test_deleting_while_it_counts(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    mine = one(context)
    folder = bars(context, mine, {"2026-03-01": [1], "2026-03-02": [1]})
    real = packages.count

    def count(path: Path, **more: Any) -> packages.Counted:
        found = real(path, **more)
        shutil.rmtree(folder, ignore_errors=True)
        return found

    monkeypatch.setattr(packages, "count", count)
    mine.count(BARS)
    mine.works.wait()
    assert not folder.exists()


def test_a_count_between_looking_and_deleting_is_no_change(context: ApplicationContext) -> None:
    mine = one(context)
    bars(context, mine, {"2026-03-01": [1], "2026-03-02": [1]})
    deleting = Deleting(mine)
    shown = deleting.plan(MyDeleteAsk(ids=[BARS], way="all"))
    mine.count(BARS)
    assert ended(mine, BARS, "count").state == "done"
    (gone,) = deleting.delete(MyDelete(ids=[BARS], way="all", token=shown.token))
    assert gone.done


def test_a_broken_file_and_ones_own_columns(context: ApplicationContext, tmp_path: Path) -> None:
    mine = one(context)
    put(mine.reader.store(), "own/things", "2026-03-01", source="own", market=None)
    identity = "raw/own/things"
    page = my_data.detail(context, "raw", "own/things")
    assert [(c.name, c.means, c.known) for c in page.columns] == [
        ("t", "", False),
        ("p", "", False),
    ]
    path = Path(files(mine, identity).files[0].path)
    broken = path.with_suffix(".zip")
    broken.write_bytes(b"no package")
    manifest = path.parent / "dataset.json"
    manifest.write_text(manifest.read_text().replace(path.name, broken.name))
    assert files(mine, identity).files[0].problem
    mine.count(identity)
    ended(mine, identity, "count")
    found = summary(mine, identity)
    assert found.problems and found.rows is None and found.checked == "part"
    assert my_data.detail(context, "raw", "own/things").rows == []


def test_many_files_come_in_pages(context: ApplicationContext) -> None:
    mine = one(context)
    shared = context.paths.data_root / "same.csv"
    shared.parent.mkdir(parents=True, exist_ok=True)
    days = [f"2026-0{m}-{d:02}" for m in range(1, 5) for d in range(1, 29)]
    put(mine.reader.store(), "own/many", *days, source="own", market=None, shared=shared)
    first = files(mine, "raw/own/many")
    assert (len(first.files), first.total, first.more) == (50, 112, 50)
    last = files(mine, "raw/own/many", 100)
    assert (len(last.files), last.more) == (12, None)


def test_the_words_come_without_asking_a_source(context: ApplicationContext) -> None:
    from forge.studio import get_data

    source = Binance([1])
    mine = one(context, httpx.MockTransport(source))
    app = FastAPI()
    app.include_router(get_data.router(context, mine.data.downloads))
    client: Any = TestClient(app)
    asked = {"source": "binance", "kind": "bars", "type": "spot", "step": "1m", "base": "ABC"}
    found = client.get("/get-data/inside", params=asked).json()
    assert found["about"]["rows"] == 1440 and found["amounts"]["opened"] is None
    assert client.get("/get-data/inside", params={"source": "x", "kind": "bars"}).json() is None
    assert source.asked == []
