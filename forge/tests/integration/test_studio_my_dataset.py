"""One dataset of My data: days, format, moved files and notebooks. Invented sources."""

import json
import time
from datetime import date
from pathlib import Path

import httpx
import pytest

from forge.datastore.store import Store
from forge.getdata import engine
from forge.getdata.jobs import Queue
from forge.lab import projects
from forge.startup.context import ApplicationContext
from forge.studio import adapters, my_data, my_dataset
from forge.studio.get_data import ProjectData
from forge.studio.my_dataset import MyOne, MyOwn, MySearch, MyWanted, MyWork, One
from forge.studio.my_rows import MyDays, row
from forge.tests.integration.test_studio_alpaca import AAPL, FAST, KEY, SECRET, Fake
from forge.tests.integration.test_studio_my_rows import context, put
from forge.tests.unit.getdata.test_engine import SPOT, TODAY, Binance, no_waiting

__all__ = ["context", "no_waiting"]

TRADES = "raw/binance/spot/abcusdt/trades"


def day(number: int) -> date:
    return date(2026, 3, number)


def days(first: int, last: int) -> list[MyDays]:
    return [MyDays(first=day(first), last=day(last))]


def one(
    context: ApplicationContext, source: httpx.MockTransport | None = None, **more: object
) -> One:
    from forge.instruments.alpaca import Key

    queue = Queue(
        context.paths.data_root,
        lambda: Store(context.paths, testing=True),
        folder="downloads-testing",
        transport=source,
        alpaca_key=lambda: Key(KEY, SECRET),
        today=TODAY,
        settings=FAST,
        **more,  # pyright: ignore[reportArgumentType]
    )
    return One(context, ProjectData(context, queue, lambda: False))


def got(mine: One, source: str, kind: str, first: int, last: int) -> None:
    from forge.getdata.jobs import GetJob, GetPart

    target = SPOT if source == "binance" else AAPL
    part = GetPart(target=target, kind="trades" if kind == "trades" else "bars", data=kind)
    mine.data.downloads.add(GetJob(source=source, parts=[part], first=day(first), last=day(last)))
    mine.data.downloads.wait()
    (*_, job) = mine.data.downloads.jobs()
    assert job.state == "done", job.message


def ended(mine: One, identity: str, action: str) -> MyWork:
    mine.works.wait()
    return next(w for w in mine.works.of(identity) if w.action == action)


def missing(mine: One, identity: str) -> list[str]:
    found = row(mine.reader.store(), mine.pair(identity), {}, {})
    return [f"{d.first.day}-{d.last.day}" for d in found.missing]


def test_only_the_missing_days_are_fetched(context: ApplicationContext) -> None:
    source = Binance([1, 2, 3, 5, 6, 7, 8])
    mine = one(context, httpx.MockTransport(source))
    got(mine, "binance", "trades", 1, 1)
    got(mine, "binance", "trades", 5, 5)
    got(mine, "binance", "trades", 8, 8)
    source.asked.clear()
    about = mine.about(TRADES)
    assert about.can_get and about.day_bytes > 0
    assert about.missing_bytes == about.day_bytes * 5
    assert missing(mine, TRADES) == ["2-4", "6-7"]
    assert "kind=trades" in about.get_data and "i=ABC" in about.get_data
    mine.get(MyWanted(id=TRADES, days=days(2, 4)))
    mine.data.downloads.wait()
    fetched = [url for url in source.asked if url.endswith(".zip")]
    assert [url[-6:-4] for url in fetched] == ["02", "03"]
    # The source has no fourth day; it is too new to be sure, so it stays missing.
    assert missing(mine, TRADES) == ["4-4", "6-7"]


def test_a_day_the_source_does_not_have_is_remembered(
    context: ApplicationContext,
) -> None:
    source = Binance([1, 3])
    mine = one(context, httpx.MockTransport(source))
    mine.data.downloads.options["today"] = date(2026, 4, 20)
    got(mine, "binance", "trades", 1, 3)
    found = row(mine.reader.store(), mine.pair(TRADES), {}, {})
    assert not found.missing
    assert [(n.first, n.asked) for n in found.nothing] == [(day(2), date(2026, 4, 20))]


def test_look_asks_only_after_a_click_and_can_be_stopped(context: ApplicationContext) -> None:
    source = Binance([1, 2, 3, 5])
    mine = one(context, httpx.MockTransport(source))
    got(mine, "binance", "trades", 1, 1)
    source.asked.clear()
    mine.about(TRADES)
    my_data.rows(context.paths, mine.reader)
    assert source.asked == []
    mine.look(TRADES)
    work = ended(mine, TRADES, "look")
    assert (work.state, work.count) == ("done", 3) and work.bytes
    assert work.days == [*days(2, 3), *days(5, 5)]
    assert not [url for url in source.asked if url.endswith(".zip")]
    # Nothing newer is an answer, not an error.
    got(mine, "binance", "trades", 1, 5)
    mine.look(TRADES)
    assert (ended(mine, TRADES, "look").state, ended(mine, TRADES, "look").count) == ("done", 0)

    def offline(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    mine.data.downloads.transport = httpx.MockTransport(offline)
    mine.look(TRADES)
    work = ended(mine, TRADES, "look")
    assert work.state == "failed" and "Your data is unchanged" in work.message

    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.3)
        return source(request)

    mine.data.downloads.transport = httpx.MockTransport(slow)
    # Slow is not an error: it is still running, and the page can go on.
    assert mine.look(TRADES).state == "running"
    source.put(6, "1")
    mine.works.stop(TRADES, "look")
    assert ended(mine, TRADES, "look").state == "stopped"


def test_alpaca_looks_converts_and_says_its_rules(context: ApplicationContext) -> None:
    fake = Fake()
    mine = one(context, httpx.MockTransport(fake))
    identity = "raw/alpaca/stock/aapl/bars-1m"
    got(mine, "alpaca", "bars-1m", 2, 3)
    about = mine.about(identity)
    assert about.converter == "ready" and about.unconverted == []
    assert "i=stock%7CAAPL" in about.get_data and about.keep
    assert about.terms and "own research only" in about.terms
    store = Store(context.paths)
    name = "alpaca/stock/aapl/bars-1m"
    table = store.location(d := store.load(name, "canonical"), d.latest.files[0]).read_bytes()
    store.delete(name, "canonical", context.paths.data_root)
    assert mine.about(identity).unconverted == days(2, 3)
    asked = len(fake.asked)
    mine.convert(identity)
    work = ended(mine, identity, "convert")
    assert (work.state, work.count) == ("done", 1), work.message
    assert len(fake.asked) == asked
    again = store.load(name, "canonical")
    assert store.location(again, again.latest.files[0]).read_bytes() == table
    assert mine.about(identity).unconverted == []
    mine.convert(identity)
    assert ended(mine, identity, "convert").count == 0
    mine.look(identity)
    assert ended(mine, identity, "look").state == "done"


def test_a_converter_that_does_not_exist(context: ApplicationContext) -> None:
    mine = one(context)
    store = Store(context.paths)
    put(store, "binance/spot/abcusdt/trades", "2026-03-01")
    put(store, "other/tables/reports", "2026-03-01", type="income-statement", market=None)
    put(store, "my-files/mine", "2026-03-01", source="my-files", market=None)
    store.rebuild()
    assert mine.about(TRADES).converter == "absent"
    with pytest.raises(engine.FinThesisError, match="isn't ready yet"):
        mine.convert(TRADES)
    assert mine.about("raw/other/tables/reports").converter == "none"
    own = mine.about("raw/my-files/mine")
    assert own.own and not own.can_get and "your own files" in own.why
    with pytest.raises(engine.FinThesisError, match="your own files"):
        mine.look("raw/my-files/mine")


def test_the_adapters_program_converts_what_it_downloaded(
    context: ApplicationContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge.tests.integration.test_datastore import NAME, adapter_folder, write
    from forge.tests.integration.test_studio_adapters import PROGRAM

    raw = context.paths.data_root / "adapters-testing/raw/x"
    raw.mkdir(parents=True)
    adapter_folder(raw, write(raw / "a.csv"))
    document = json.loads((raw / "dataset.json").read_text())
    (raw / "dataset.json").write_text(json.dumps(document | {"kind": "raw"}))
    adapter_folder(tmp_path / "made", write(tmp_path / "made/a.parquet"))
    store = Store(context.paths)
    store.add(raw)
    monkeypatch.setenv("FINTHESIS_ADAPTERS", str(tmp_path / "program"))
    mine = one(context)
    mine.programs = adapters.Downloads(context)
    identity = f"raw/{NAME}"
    assert mine.about(identity).converter == "absent" and not mine.about(identity).own
    import sys

    program = tmp_path / "program"
    program.write_text(PROGRAM.format(python=sys.executable, folder=str(tmp_path), name=NAME))
    program.chmod(0o755)
    assert mine.about(identity).converter == "ready"
    mine.convert(identity)
    work = ended(mine, identity, "convert")
    assert work.state == "done", work.message
    assert mine.pair(identity).standard
    asked = [json.loads(line) for line in (tmp_path / "asked").read_text().splitlines()]
    assert [line[0] for line in asked] == ["convert", "check"]


def test_moved_files_are_found_by_what_is_in_them(
    context: ApplicationContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    own = tmp_path / "own"
    own.mkdir()
    for number in range(4):
        (own / f"{number}.csv").write_text(f"file {number}\n")
    store = Store(context.paths)
    store.add(own, name="my-files/x", type="trades", origin="my-files")
    before = json.loads((store.folder("raw", "my-files/x") / "dataset.json").read_text())
    away = tmp_path / "away/deeper"
    away.mkdir(parents=True)
    (own / "0.csv").rename(away / "0.csv")
    # Renamed, and there twice; one of them still has its name.
    (own / "1.csv").rename(away / "other name.csv")
    (away / "1.csv").write_text("file 1\n")
    # The right name and size, and something else inside.
    (own / "2.csv").unlink()
    (away / "2.csv").write_text("FILE 2\n")
    mine = one(context)
    identity = "raw/my-files/x"
    mine.search(MySearch(id=identity, folder=str(tmp_path / "away")))
    work = ended(mine, identity, "find")
    assert (work.state, work.count, work.lost) == ("done", 2, 1)
    assert sorted(f.name for f in work.found) == ["0.csv", "1.csv"]
    assert work.different == [str(away / "2.csv")]
    # Nothing is saved before the user says so, and then only the places change.
    manifest = store.folder("raw", "my-files/x") / "dataset.json"
    assert json.loads(manifest.read_text()) == before
    assert mine.save(identity) == 2
    after = {f.origin: f.path for f in store.load("my-files/x").latest.files}
    assert after[str(own / "0.csv")] == str(away / "0.csv")
    assert after[str(own / "1.csv")] == str(away / "1.csv")
    assert after[str(own / "2.csv")] == str(own / "2.csv")
    assert (away / "other name.csv").is_file() and store.rebuild() == 1
    with pytest.raises(engine.FinThesisError, match="Look for the files first"):
        mine.save(identity)
    with pytest.raises(engine.FinThesisError, match="home folder"):
        mine.search(MySearch(id=identity, folder="/etc"))


def test_own_files_are_added_where_they_are(
    context: ApplicationContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    own = tmp_path / "recordings"
    own.mkdir()
    (own / "a.csv").write_text("1\n")
    (own / ".hidden").mkdir()
    mine = one(context)
    listing = mine.folder(str(tmp_path))
    assert "recordings" in listing.folders and ".hidden" not in mine.folder(str(own)).folders
    body = MyOwn(path=str(own), name="My recording", kind="order-book", first=day(2), last=day(4))
    mine.add_own(body)
    assert ended(mine, my_dataset.OWN, "add").message == "raw/my-files/my-recording"
    (found,) = my_data.rows(context.paths, mine.reader).rows
    assert (found.market, found.kind, found.source_name) == (
        "My recording",
        "Order book",
        "My files",
    )
    assert (found.first, found.last, found.known) == (day(2), day(4), False)
    assert [p.name for p in own.iterdir() if p.is_file()] == ["a.csv"]
    with pytest.raises(engine.FinThesisError, match="already have"):
        mine.add_own(body)
    with pytest.raises(engine.FinThesisError, match="both"):
        mine.add_own(body.model_copy(update={"last": None, "name": "x"}))


def test_first_rows_also_inside_archives(context: ApplicationContext) -> None:
    mine = one(context, httpx.MockTransport(Binance([1])))
    got(mine, "binance", "trades", 1, 1)
    detail = my_data.detail(context, "raw", TRADES.removeprefix("raw/"))
    assert [c.name for c in detail.columns][:4] == ["trade_id", "price", "qty", "quote_qty"]
    assert detail.rows[0][:2] == ["1", "100"]
    mine = one(context, httpx.MockTransport(Fake()))
    got(mine, "alpaca", "bars-1d", 2, 3)
    detail = my_data.detail(context, "raw", "alpaca/stock/aapl/bars-1d")
    assert [c.name for c in detail.columns][:2] == ["t", "o"] and detail.rows[0][1] == "10.5"


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_originals_open_in_a_new_and_an_existing_notebook(
    context: ApplicationContext, editor: str
) -> None:
    mine = one(context, httpx.MockTransport(Binance([1, 2])))
    got(mine, "binance", "trades", 1, 2)
    made = projects.initialize(context.paths, "study")
    body = my_data.MyAppend.model_validate(
        {
            "kind": "raw",
            "name": TRADES.removeprefix("raw/"),
            "project": made.id,
            "editor": editor,
        }
    )
    first = my_data.new_notebook(context, body)
    folder = projects.resolve(context.paths, "study").directory
    path = folder / first.notebook
    suffix = ".py" if editor == "marimo" else ".ipynb"
    assert path.suffix == suffix and "one_day(" in path.read_text()
    # Another notebook gets one cell, which works alone.
    empty = my_data.new_notebook(context, body)
    other = folder / empty.notebook
    if editor == "marimo":
        other.write_text(
            "import marimo\n\napp = marimo.App()\n\n\n@app.cell\ndef _():\n    date = 1\n"
            '    return (date,)\n\n\nif __name__ == "__main__":\n    app.run()\n'
        )
    else:
        other.write_text(json.dumps({"cells": [], "nbformat": 4, "nbformat_minor": 5}))
    change = body.model_copy(update={"notebook": empty.notebook})
    added = my_data.append(context, change)
    assert added.added and added.variable == "trades_1"
    assert my_data.append(context, change).added is False
    text = other.read_text()
    if editor == "marimo":
        compile(text, "x.py", "exec")
        assert "return trades_1, read_trades_1" in text
    else:
        given: dict[str, object] = {}
        exec(json.loads(text)["cells"][-1]["source"], given)
        assert given["trades_1"].height == 1  # pyright: ignore


def test_a_row_that_has_gone(context: ApplicationContext) -> None:
    with pytest.raises(engine.FinThesisError, match="no longer on the list"):
        one(context).about(MyOne(id=TRADES).id)
