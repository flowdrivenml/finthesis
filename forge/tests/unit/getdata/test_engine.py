"""Get data with invented files. Nothing leaves this computer."""

import asyncio
import errno
import hashlib
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

from forge.datastore.store import Store
from forge.getdata import engine, notebook
from forge.getdata.targets import DataTarget, category
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.paths import ProjectPaths

TODAY = date(2026, 3, 10)
FAST = HttpSettings(requests_per_second=1000)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(engine.RATE_CAPS, "binance", 1000)


SPOT = DataTarget(source="binance", type="spot", category="spot", symbol="ABCUSDT", base="ABC")


def zipped(name: str, text: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        # A fixed date, so the same rows always give the same bytes.
        archive.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), text)
    return out.getvalue()


class Binance:
    """A bucket listing, the files and their checksums."""

    def __init__(self, days: list[int]) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.wrong: set[str] = set()
        for day in days:
            self.put(day, "100")

    def put(self, day: int, price: str, symbol: str = "ABCUSDT") -> None:
        name = f"{symbol}-trades-2026-03-{day:02}"
        stamp = 1772323200_000000 + (day - 1) * 86400_000000
        row = f"{day},{price},1,100,{stamp},False,True\n"
        self.files[f"{name}.zip"] = zipped(f"{name}.csv", row)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "GET":
            self.asked.append(url)
        name = request.url.path.rsplit("/", 1)[-1]
        if "s3-ap-northeast-1" in url:
            prefix = request.url.params["prefix"]
            entries = "".join(
                f"<Contents><Key>{prefix}{n}</Key>"
                f'<ETag>"{hashlib.md5(body).hexdigest()}"</ETag></Contents>'
                for n, body in sorted(self.files.items())
                if f"/{n.split('-')[0]}/" in prefix
            )
            return httpx.Response(
                200,
                text='<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<IsTruncated>false</IsTruncated>{entries}</ListBucketResult>",
            )
        if name.endswith(".CHECKSUM"):
            body = self.files[name.removesuffix(".CHECKSUM")]
            digest = "0" * 64 if name.removesuffix(".CHECKSUM") in self.wrong else None
            return httpx.Response(200, text=f"{digest or hashlib.sha256(body).hexdigest()}  x")
        size = {"content-length": str(len(self.files[name]))}
        if request.method == "HEAD":
            return httpx.Response(200, headers=size)
        return httpx.Response(200, headers=size, stream=httpx.ByteStream(self.files[name]))


def workspace(root: Path) -> tuple[Store, Path]:
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge" / "pyproject.toml").touch()
    return Store(ProjectPaths(root, root / "data"), testing=True), root / "data"


def get(
    source: Binance, data: Store, root: Path, first: int, last: int, **more: object
) -> engine.Progress:
    progress = engine.Progress()
    asyncio.run(
        engine.run(
            SPOT,
            "trades",
            date(2026, 3, first),
            date(2026, 3, last),
            data,
            root,
            progress,
            transport=httpx.MockTransport(source),
            today=TODAY,
            settings=FAST,
            **more,  # pyright: ignore[reportArgumentType]
        )
    )
    return progress


def test_files_are_kept_unchanged_with_their_dates(tmp_path: Path) -> None:
    source, (data, root) = Binance([1, 2]), workspace(tmp_path)
    progress = get(source, data, root, 1, 3)
    assert (progress.done, progress.days) == (2, 2)
    assert "3 Mar does not exist at Binance." in progress.message
    dataset = data.load("binance/spot/abcusdt/trades", "raw")
    assert dataset.markets[0].symbol == "ABCUSDT" and dataset.markets[0].base == "ABC"
    first = dataset.latest.files[0]
    assert (
        data.location(dataset, first).read_bytes() == source.files["ABCUSDT-trades-2026-03-01.zip"]
    )
    assert first.start_time == engine.nanoseconds(engine.moment(date(2026, 3, 1)))
    kept = first.model_dump()
    assert kept["url"].endswith("2026-03-01.zip") and len(kept["source_checksum"]) == 64
    assert data.entries()[0].start_time == first.start_time

    # Only the missing day is fetched; a day already here is not asked for again.
    source.put(3, "100")
    source.asked.clear()
    assert get(source, data, root, 1, 3).done == 1
    assert [u.rsplit("/", 1)[-1] for u in source.asked if u.endswith(".zip")] == [
        "ABCUSDT-trades-2026-03-03.zip"
    ]
    assert get(source, data, root, 1, 3).message == "You already have this."


def test_a_corrected_day_goes_beside_the_old_file(tmp_path: Path) -> None:
    source, (data, root) = Binance([1]), workspace(tmp_path)
    get(source, data, root, 1, 1)
    before = data.load("binance/spot/abcusdt/trades", "raw")
    old = data.location(before, before.latest.files[0])
    original = old.read_bytes()
    source.put(1, "101")
    get(source, data, root, 1, 1)
    after = data.load("binance/spot/abcusdt/trades", "raw")
    (new,) = after.latest.files
    assert after.latest.version == 2 and data.location(after, new) != old
    assert old.read_bytes() == original
    assert data.state(after, after.version(1)) == "ready"


def test_a_wrong_checksum_adds_nothing_of_that_file(tmp_path: Path) -> None:
    source, (data, root) = Binance([1, 2]), workspace(tmp_path)
    source.wrong.add("ABCUSDT-trades-2026-03-02.zip")
    with pytest.raises(FinThesisError, match="checksum"):
        get(source, data, root, 1, 2)
    dataset = data.load("binance/spot/abcusdt/trades", "raw")
    assert [f.model_dump()["key"] for f in dataset.latest.files] == [
        "ABCUSDT-trades-2026-03-01.zip"
    ]
    assert not list((root / "downloads").rglob("*.part"))


def test_stop_keeps_what_is_complete_and_the_next_run_finishes(tmp_path: Path) -> None:
    source, (data, root) = Binance([1, 2, 3]), workspace(tmp_path)
    progress = engine.Progress()
    with pytest.raises(engine.Stopped):
        asyncio.run(
            engine.run(
                SPOT, "trades", date(2026, 3, 1), date(2026, 3, 3), data, root, progress,
                transport=httpx.MockTransport(source), today=TODAY, settings=FAST,
                stopped=lambda: progress.done >= 1,
            )
        )  # fmt: skip
    assert len(data.load("binance/spot/abcusdt/trades", "raw").latest.files) == 1
    assert get(source, data, root, 1, 3).done == 2


def test_one_day_is_the_latest_there(tmp_path: Path) -> None:
    source, (data, root) = Binance([4, 5]), workspace(tmp_path)
    progress = get(source, data, root, 1, 9, one_day=True)
    assert (progress.done, progress.days, progress.days_wanted) == (1, 1, 1)


def test_a_big_download_asks_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, (data, root) = Binance([1]), workspace(tmp_path)
    monkeypatch.setattr(engine, "BIG", 1)
    with pytest.raises(engine.TooBig) as asked:
        get(source, data, root, 1, 1)
    assert asked.value.size > 1 and not data.entries()
    assert get(source, data, root, 1, 1, confirmed=True).done == 1


def test_names_say_which_market_and_which_files_hold_more(tmp_path: Path) -> None:
    perp = DataTarget(source="bybit", type="perpetual", category="linear", symbol="BTCUSDT")
    spot = DataTarget(source="bybit", type="spot", category="spot", symbol="BTCUSDT")
    assert spot.dataset("trades") != perp.dataset("trades")
    assert category("perpetual", "coinm") == category("future", "futures_btc") == "inverse"
    swap = DataTarget(source="okx", type="perpetual", category="linear", symbol="BTC-USDT-SWAP")
    assert swap.scope.identifier == "BTC-USDT" and swap.family is None
    future = DataTarget(source="okx", type="future", category="linear", symbol="BTC-USDT-261225")
    assert "whole BTC-USDT family" in str(future.family)
    assert future.dataset("trades") != swap.dataset("trades")
    option = DataTarget(
        source="bybit", type="option", category="option", symbol="BTC-1", base="BTC"
    )
    assert "per coin" in str(option.family) and option.scope.kind == "base_coin"


def test_the_notebook_opens_a_file_without_a_heading_row(tmp_path: Path) -> None:
    source, (data, root) = Binance([1, 2]), workspace(tmp_path)
    get(source, data, root, 1, 2)
    opened = notebook.Source(
        SPOT, data.folder("raw", "binance/spot/abcusdt/trades"), date(2026, 3, 1), date(2026, 3, 2)
    )
    cells = json.loads(notebook.content("jupyter", [opened]))["cells"]
    names: dict[str, object] = {}
    for cell in cells:
        exec(cell["source"], names)
    frame = names["trades_1"]
    assert frame.columns[:2] == ["trade_id", "price"] and frame["trade_id"].to_list() == [1]  # pyright: ignore
    compile(notebook.content("marimo", [opened]), "notebook", "exec")


def test_a_full_disk_keeps_what_arrived_and_leaves_no_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, (data, root) = Binance([1, 2]), workspace(tmp_path)
    real = engine.transfer

    async def full(http: HttpClient, url: str, path: Path, **more: object) -> tuple[int, str]:
        if url.endswith("-02.zip"):
            path.write_bytes(b"half")  # noqa: ASYNC240
            raise OSError(errno.ENOSPC, "No space left on device")
        return await real(http, url, path, **more)  # pyright: ignore[reportArgumentType]

    monkeypatch.setattr(engine, "transfer", full)
    with pytest.raises(FinThesisError, match="No space left on device"):
        get(source, data, root, 1, 2)
    assert len(data.load("binance/spot/abcusdt/trades", "raw").latest.files) == 1
    assert not list((root / "downloads").rglob("*.part"))
    monkeypatch.setattr(engine, "transfer", real)
    assert get(source, data, root, 1, 2).done == 1
