"""CryptoHFTData with invented hour files. Nothing leaves this computer."""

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
from forge.getdata.more import base, cryptohftdata
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .more_sources import context, job, paths_of, queue, run

BTC = SourceTarget(source="cryptohftdata", venue="bybit", type="perpetual", symbol="BTCUSDT")
NAME = "cryptohftdata/bybit/btcusdt/liquidations"
DAY = date(2026, 3, 2)


def hour_file(price: str = "100.5", hour: int = 0) -> bytes:
    start = 1772409600_000 + hour * 3_600_000
    table = pa.table(
        {
            "received_time": [start * 1_000_000 + 5],
            "event_time": [start + 1],
            "trade_time": [start + 1],
            "symbol": ["BTCUSDT"],
            "side": ["SELL"],
            "price": [price],
            "quantity": ["0.5"],
        }
    )
    out = io.BytesIO()
    parquet.write_table(table, out, compression="zstd")
    return out.getvalue()


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cryptohftdata, "PACE", {"anonymous": 1000.0, "keyed": 1000.0})


class Source:
    """Serves hours of one day; every other hour is a 404, as the real one does."""

    def __init__(self, hours: tuple[int, ...] = (0, 5)) -> None:
        self.files = {
            f"bybit/{DAY}/{h:02}/BTCUSDT_liquidations.parquet": hour_file(hour=h) for h in hours
        }
        self.asked: list[str] = []
        self.headers: list[httpx.Headers] = []
        self.etag: str | None = None
        self.answer: dict[str, list[httpx.Response]] = {}
        self.offline = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.offline:
            raise httpx.ConnectError("offline", request=request)
        self.headers.append(request.headers)
        path = request.url.path
        if path.endswith("/symbols"):
            return httpx.Response(200, json={"symbols": ["BTCUSDT", "1000BTCUSDT"]})
        if path.endswith("/jwt-token"):
            if request.headers["x-api-key"] != "invented-key":
                return httpx.Response(401, json={"error": "no"})
            return httpx.Response(200, json={"jwt_token": "invented-token"})
        file = request.url.params["file"]
        self.asked.append(file)
        if self.answer.get(file):
            return self.answer[file].pop(0)
        if file not in self.files:
            return httpx.Response(404, json={"code": "not_found"})
        body = self.files[file]
        etag = self.etag or f'"{hashlib.md5(body).hexdigest()}"'
        return httpx.Response(
            200,
            headers={"content-length": str(len(body)), "etag": etag},
            stream=httpx.ByteStream(body),
        )


def hour(number: int) -> str:
    return f"bybit/{DAY}/{number:02}/BTCUSDT_liquidations.parquet"


def ctx_for(root: Path, source: Source, **more: object) -> base.Context:
    return context(root, httpx.MockTransport(source), **more)


def test_a_day_is_24_requests_and_empty_hours_are_remembered(tmp_path: Path) -> None:
    source = Source()
    ctx = ctx_for(tmp_path, source)
    progress = run(ctx, BTC, "liquidations", DAY, DAY)
    assert len(source.asked) == 24 and progress.done == 24
    assert "no file for 22 of 24 hours" in progress.message
    held = engine.held_files(ctx.data, NAME)
    assert [f["key"] for f in held] == [f"{DAY}T00", f"{DAY}T05"]
    # Unchanged: exactly the bytes the source sent, checked against its MD5.
    assert Path(str(held[0]["path"])).read_bytes() == source.files[hour(0)]
    assert str(held[0]["source_checksum"]).startswith("md5:")
    dataset = ctx.data.load(NAME, "raw")
    assert dataset.type == "liquidations" and dataset.format == "parquet"
    assert "Do not share" in str(dataset.terms)
    assert (ctx.downloads / "cryptohftdata/.gitignore").read_text() == "*\n"
    # The same day again: nothing is asked.
    source.asked.clear()
    assert run(ctx, BTC, "liquidations", DAY, DAY).message.startswith("You already have this.")
    assert not source.asked


def test_a_day_with_nothing_is_not_an_error(tmp_path: Path) -> None:
    source = Source(hours=())
    ctx = ctx_for(tmp_path, source)
    assert "has nothing for BTCUSDT" in run(ctx, BTC, "liquidations", DAY, DAY).message
    assert not (ctx.data.folder("raw", NAME) / "dataset.json").exists()
    assert base.Nothing(ctx, NAME).seen[f"{DAY}T07"] == "2026-03-10"


def test_a_recent_empty_hour_is_asked_again(tmp_path: Path) -> None:
    source = Source(hours=())
    ctx = ctx_for(tmp_path, source)
    yesterday = date(2026, 3, 9)
    run(ctx, BTC, "liquidations", yesterday, yesterday)
    source.asked.clear()
    run(ctx, BTC, "liquidations", yesterday, yesterday)
    assert len(source.asked) == 24


def test_a_corrected_file_is_kept_beside_the_old_one(tmp_path: Path) -> None:
    source = Source(hours=(0,))
    ctx = ctx_for(tmp_path, source)
    run(ctx, BTC, "liquidations", DAY, DAY)
    (old,) = paths_of(ctx, NAME)
    before = old.read_bytes()
    source.files[hour(0)] = hour_file("101.0")
    ctx.refresh = True
    run(ctx, BTC, "liquidations", DAY, DAY)
    (new,) = paths_of(ctx, NAME)
    assert new != old and old.read_bytes() == before
    assert ctx.data.load(NAME, "raw").latest.version == 2


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda s: setattr(s, "etag", '"' + "0" * 32 + '"'), "checksum"),
        (lambda s: s.files.update({hour(0): b"<html>sorry</html>"}), "not a whole Parquet"),
        (
            lambda s: s.answer.update(
                {
                    hour(0): [
                        httpx.Response(
                            200,
                            headers={"content-length": "999"},
                            stream=httpx.ByteStream(b"PAR1"),
                        )
                    ]
                }
            ),
            "incomplete",
        ),
        (lambda s: s.answer.update({hour(0): [httpx.Response(500)]}), "HTTP 500"),
    ],
)
def test_a_bad_file_is_not_kept(tmp_path: Path, change: object, said: str) -> None:
    source = Source(hours=(0,))
    change(source)  # pyright: ignore
    ctx = ctx_for(tmp_path, source)
    with pytest.raises(FinThesisError, match=said):
        run(ctx, BTC, "liquidations", DAY, DAY)
    assert not engine.held_files(ctx.data, NAME)
    assert not list((ctx.downloads / NAME).glob("*"))


def test_too_many_requests_waits_as_told(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(base.asyncio, "sleep", sleep)
    source = Source(hours=(0,))
    source.answer[hour(0)] = [httpx.Response(429, headers={"retry-after": "45"})]
    ctx = ctx_for(tmp_path, source)
    run(ctx, BTC, "liquidations", DAY, DAY)
    assert sum(waited) == 45 and source.asked.count(hour(0)) == 2
    assert len(paths_of(ctx, NAME)) == 1


def test_offline_stops_after_a_few_tries(tmp_path: Path) -> None:
    source = Source()
    source.offline = True
    with pytest.raises(FinThesisError, match="24 of 24 files did not arrive"):
        run(ctx_for(tmp_path, source), BTC, "liquidations", DAY, DAY)
    assert len(source.headers) == 0


def test_a_full_disk_stops_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: object) -> Path:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(base, "place", full)
    source = Source()
    ctx = ctx_for(tmp_path, source)
    with pytest.raises(FinThesisError, match="No space left"):
        run(ctx, BTC, "liquidations", DAY, DAY)
    assert len(source.asked) == 1 and not list((ctx.downloads / NAME).glob("*"))


def test_stop_keeps_complete_files_and_continue_fetches_the_rest(tmp_path: Path) -> None:
    source = Source()
    ctx = ctx_for(tmp_path, source)
    stop = {"after": 3}
    ctx.stopped = lambda: len(source.asked) >= stop["after"]
    with pytest.raises(engine.Stopped):
        run(ctx, BTC, "liquidations", DAY, DAY)
    assert len(paths_of(ctx, NAME)) == 1
    stop["after"] = 1000
    source.asked.clear()
    run(ctx, BTC, "liquidations", DAY, DAY)
    assert hour(0) not in source.asked and len(paths_of(ctx, NAME)) == 2


def test_the_queue_and_its_notebook(tmp_path: Path) -> None:
    source = Source()
    ctx = ctx_for(tmp_path, source)
    downloads = queue(ctx)
    downloads.add(job(BTC, "liquidations", DAY, DAY))
    downloads.wait()
    (done,) = downloads.jobs()
    assert (done.state, done.done, done.label) == ("done", 24, "CryptoHFTData BTCUSDT")
    cells = [notebook.Source(BTC, ctx.data.folder("raw", NAME), DAY, DAY, "liquidations")]
    for editor, suffix in (("marimo", "py"), ("jupyter", "ipynb")):
        text = notebook.content(editor, cells)  # pyright: ignore[reportArgumentType]
        assert "Do not share or publish" in text and "Binance and Aster" in text
        if suffix == "py":
            path = tmp_path / "n.py"
            path.write_text(text + "\n")
            # The notebook really reads the files.
            check = (
                "import runpy\n"
                f"found = runpy.run_path({str(path)!r})['app'].run()[1]\n"
                "frame = found['liquidations_1']\n"
                "assert frame.height == 2, frame\n"
                "assert str(frame['time'][0]) == '2026-03-02 00:00:00.001000+00:00', frame['time'][0]\n"
            )
            subprocess.run([sys.executable, "-c", check], check=True)


def test_without_a_key_nothing_is_sent_and_with_one_only_a_token(tmp_path: Path) -> None:
    source = Source(hours=(0,))
    ctx = ctx_for(tmp_path, source)
    run(ctx, BTC, "liquidations", DAY, DAY)
    assert all("authorization" not in h and "x-api-key" not in h for h in source.headers)
    source.headers.clear()
    keyed = ctx_for(tmp_path, source, key="invented-key", refresh=True)
    run(keyed, BTC, "liquidations", DAY, DAY)
    assert source.headers[0]["x-api-key"] == "invented-key"
    assert all(h["authorization"] == "Bearer invented-token" for h in source.headers[1:])
    with pytest.raises(FinThesisError, match="did not accept the key"):
        run(ctx_for(tmp_path, source, key="wrong-key", refresh=True), BTC, "liquidations", DAY, DAY)


def test_dates_the_exchange_does_not_have(tmp_path: Path) -> None:
    ctx = ctx_for(tmp_path, Source())
    lighter = BTC.model_copy(update={"venue": "lighter"})
    with pytest.raises(FinThesisError, match="starts on 30 Dec 2025"):
        run(ctx, lighter, "liquidations", date(2025, 8, 1), date(2025, 8, 2))
    with pytest.raises(FinThesisError, match="does not record"):
        cryptohftdata.venue("bybit_spot", "liquidations")


def test_odd_symbols_get_folders_of_their_own() -> None:
    names = {
        SourceTarget(
            source="cryptohftdata", venue="hyperliquid_futures", type="perpetual", symbol=s
        ).dataset("trades")
        for s in ("CASH:GOLD", "CASH-GOLD", "cash-gold", "kPEPE", "KPEPE", "../x")
    }
    assert len(names) == 6
    for name in names:
        from forge.datastore.store import valid_name

        valid_name(name)
