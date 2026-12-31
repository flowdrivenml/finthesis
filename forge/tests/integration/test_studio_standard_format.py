"""Binance trades in the Standard format, from the download to the notebook.

The files are invented. A small program stands in for finthesis-adapters; one test uses
the real one, when ``FINTHESIS_ADAPTERS_TEST`` says where it is.
"""

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import httpx
import polars as pl
import pytest

from forge.datastore.reading import data
from forge.datastore.store import Store
from forge.getdata import engine, standard
from forge.getdata.jobs import GetJob, GetPart
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import adapters, get_data
from forge.studio.my_dataset import One
from forge.studio.my_rows import row
from forge.tests.integration.test_studio_my_dataset import TRADES, day, days, ended, got, one
from forge.tests.integration.test_studio_my_rows import context
from forge.tests.unit.getdata.test_engine import SPOT, Binance, no_waiting

__all__ = ["context", "no_waiting"]

NAME = "binance/spot/abcusdt/trades"
FAKE = Path(__file__).with_name("standard_program.py")


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "program"
    path.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{FAKE}' '{tmp_path}' \"$@\"\n")
    path.chmod(0o755)
    monkeypatch.setenv("FINTHESIS_ADAPTERS", str(path))
    return path


def start(context: ApplicationContext, *numbers: int, first: str = "100") -> tuple[One, Binance]:
    source = Binance([])
    for number in numbers:
        source.put(number, first)
    mine = one(context, httpx.MockTransport(source), standard=adapters.standard(context))
    return mine, source


def ordered(mine: One, first: int, last: int, **more: object) -> GetJob:
    part = GetPart(target=SPOT, kind="trades", data="trades")
    job = GetJob(source="binance", parts=[part], first=day(first), last=day(last), standard=True)
    mine.data.downloads.add(job.model_copy(update=more))
    mine.data.downloads.wait()
    return mine.data.downloads.jobs()[-1]


def made(context: ApplicationContext) -> list[str]:
    try:
        files = Store(context.paths, testing=True).load(NAME, "canonical").latest.files
    except FinThesisError:
        return []
    return sorted(str((file.model_extra or {})["key"]) for file in files)


def left_over(context: ApplicationContext) -> list[Path]:
    """Anything that is not a finished result."""
    out = context.paths.data_root / "adapters-testing"
    known = {".making.lock"}
    try:
        files = Store(context.paths, testing=True).load(NAME, "canonical").versions
        known |= {Path(f.path).name for version in files for f in version.files}
    except FinThesisError:
        pass
    return [path for path in out.rglob("*") if path.is_file() and path.name not in known]


def test_the_original_and_the_standard_format_together(
    context: ApplicationContext, program: Path
) -> None:
    mine, source = start(context, 1, 2)
    job = ordered(mine, 1, 2)
    # The size is always said first, with what the Standard format needs.
    assert job.state == "confirm" and job.size and job.standard_size == job.size // 2
    assert made(context) == []
    mine.data.downloads.resume(job.id, confirmed=True)
    mine.data.downloads.wait()
    (job,) = mine.data.downloads.jobs()
    assert job.state == "done", job.message
    assert "The Standard format is here too." in job.message
    assert "One file has notes" in job.message
    assert made(context) == ["2026-03-01", "2026-03-02"]
    about = mine.about(TRADES)
    assert (about.converter, about.unconverted, about.program) == ("ready", [], "")
    assert about.standard == about.original == NAME
    assert about.made and (about.made.files, about.made.rows, about.made.noted) == (2, 4, 1)
    assert about.made.notes[0].text == "3 trade numbers are skipped"
    assert row(mine.reader.store(), mine.pair(TRADES), {}, {}).format == "converted"
    assert left_over(context) == []
    # The same order again changes nothing and downloads nothing.
    asked = [line for line in source.asked if "zip" in line]
    version = Store(context.paths).load(NAME, "canonical").latest
    job = ordered(mine, 1, 2, confirmed=True)
    assert job.state == "done"
    assert [line for line in source.asked if "zip" in line and "CHECKSUM" not in line] == [
        line for line in asked if "CHECKSUM" not in line
    ]
    assert Store(context.paths).load(NAME, "canonical").latest == version


def test_what_is_here_is_converted_and_not_downloaded_again(
    context: ApplicationContext, program: Path
) -> None:
    mine, source = start(context, 1, 2, 3)
    got(mine, "binance", "trades", 1, 3)
    store = Store(context.paths)
    raw = store.load(NAME, "raw")
    before = {f.path: Path(store.location(raw, f)).read_bytes() for f in raw.latest.files}
    asked = len(source.asked)
    about = mine.about(TRADES)
    assert about.converter == "ready" and about.unconverted == days(1, 3)
    assert about.standard_bytes == round(sum(f.bytes for f in raw.latest.files) / 2)
    mine.convert(TRADES, days(2, 2))
    assert ended(mine, TRADES, "convert").state == "done"
    assert made(context) == ["2026-03-02"]
    assert mine.about(TRADES).unconverted == [*days(1, 1), *days(3, 3)]
    assert row(store, mine.pair(TRADES), {}, {}).format == "partly"
    mine.convert(TRADES)
    work = ended(mine, TRADES, "convert")
    assert (work.state, work.count, work.done, work.total) == ("done", 2, 2, 2)
    assert mine.about(TRADES).unconverted == []
    assert len(source.asked) == asked
    # The originals are exactly as they were.
    after = store.load(NAME, "raw").latest.files
    assert [(f.path, f.fingerprint) for f in after] == [
        (f.path, f.fingerprint) for f in raw.latest.files
    ]
    assert {p: Path(p).read_bytes() for p in before} == before


def test_a_corrected_original_is_converted_again_and_the_old_result_stays(
    context: ApplicationContext, program: Path
) -> None:
    mine, source = start(context, 1)
    got(mine, "binance", "trades", 1, 1)
    mine.convert(TRADES)
    ended(mine, TRADES, "convert")
    store = Store(context.paths)
    (old,) = store.load(NAME, "canonical").latest.files
    source.put(1, "200")
    got(mine, "binance", "trades", 1, 1)
    assert mine.about(TRADES).unconverted == days(1, 1)
    assert row(store, mine.pair(TRADES), {}, {}).format == "partly"
    mine.convert(TRADES)
    assert ended(mine, TRADES, "convert").state == "done"
    dataset = store.load(NAME, "canonical")
    assert [version.version for version in dataset.versions] == [1, 2]
    (new,) = dataset.latest.files
    assert standard.original_of(new) != standard.original_of(old)
    assert Path(old.path).is_file() and Path(new.path).is_file()


def test_a_failure_keeps_what_is_finished_and_says_why(
    context: ApplicationContext, program: Path, tmp_path: Path
) -> None:
    mine, _ = start(context, 1, 2, 3)
    got(mine, "binance", "trades", 1, 3)
    (tmp_path / "fail").write_text("2026-03-02")
    mine.convert(TRADES)
    work = ended(mine, TRADES, "convert")
    assert (work.state, work.message) == ("failed", "2026-03-02: nothing was made: line 3 is odd")
    assert made(context) == ["2026-03-01"] and left_over(context) == []
    job = ordered(mine, 1, 3, confirmed=True)
    assert job.state == "failed"
    assert "The original is here, but not the Standard format. 2026-03-02" in job.message
    (tmp_path / "fail").unlink()
    mine.data.downloads.resume(job.id)
    mine.data.downloads.wait()
    assert mine.data.downloads.jobs()[-1].state == "done"
    assert made(context) == ["2026-03-01", "2026-03-02", "2026-03-03"]


def test_it_can_be_stopped_and_goes_on_later(
    context: ApplicationContext, program: Path, tmp_path: Path
) -> None:
    mine, _ = start(context, 1, 2)
    got(mine, "binance", "trades", 1, 2)
    (tmp_path / "wait").write_text("2026-03-02")
    mine.convert(TRADES)
    for _ in range(200):
        if (tmp_path / "waiting").exists():
            break
        time.sleep(0.05)
    mine.works.stop(TRADES, "convert")
    assert ended(mine, TRADES, "convert").state == "stopped"
    assert made(context) == ["2026-03-01"] and left_over(context) == []
    # Studio itself was cut off: what it left is cleared by the next conversion.
    cut = context.paths.data_root / "adapters-testing/.making/x/half.parquet"
    cut.parent.mkdir(parents=True)
    cut.write_text("half")
    (tmp_path / "wait").unlink()
    mine.convert(TRADES)
    assert ended(mine, TRADES, "convert").state == "done"
    assert made(context) == ["2026-03-01", "2026-03-02"] and left_over(context) == []


def test_two_at_once_wait_for_each_other(context: ApplicationContext, program: Path) -> None:
    mine, _ = start(context, 1)
    got(mine, "binance", "trades", 1, 1)
    maker = adapters.standard(context)
    with maker._alone(lambda: False):  # pyright: ignore[reportPrivateUsage]
        mine.convert(TRADES)
        time.sleep(0.5)
        assert made(context) == []
    assert ended(mine, TRADES, "convert").state == "done"
    assert made(context) == ["2026-03-01"]


def test_a_full_disk_stops_before_anything_is_made(
    context: ApplicationContext, program: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine, _ = start(context, 1)
    got(mine, "binance", "trades", 1, 1)
    monkeypatch.setattr(engine, "KEEP_FREE", 10**18)
    mine.convert(TRADES)
    work = ended(mine, TRADES, "convert")
    assert work.state == "failed" and "not enough room" in work.message
    assert made(context) == [] and left_over(context) == []


def test_a_month_and_its_day_are_not_mixed(context: ApplicationContext, program: Path) -> None:
    mine, _ = start(context, 1, 2)
    got(mine, "binance", "trades", 1, 2)
    mine.works.wait()  # Counting the rows writes to the same file.
    manifest = Store(context.paths).folder("raw", NAME) / "dataset.json"
    document = json.loads(manifest.read_text())
    first, second = document["versions"][-1]["files"]
    second["start_time"] = first["start_time"]
    manifest.write_text(json.dumps(document))
    mine.convert(TRADES)
    work = ended(mine, TRADES, "convert")
    assert work.state == "failed" and "hold the same days" in work.message


@pytest.mark.parametrize(
    ("says", "state"),
    [
        (None, "missing"),
        ("not JSON", "old"),
        ('{"program": "finthesis-adapters"}', "old"),
        ("formats", "old"),
        ("fails", "old"),
    ],
)
def test_without_a_fitting_program_the_original_still_works(
    context: ApplicationContext, program: Path, tmp_path: Path, says: str | None, state: str
) -> None:
    if says is None:
        program.unlink()
    else:
        (tmp_path / "says").write_text(says)
    mine, _ = start(context, 1)
    got(mine, "binance", "trades", 1, 1)
    about = mine.about(TRADES)
    assert (about.converter, about.program) == ("absent", state)
    with pytest.raises(FinThesisError, match="isn't ready yet"):
        mine.convert(TRADES)
    job = ordered(mine, 1, 1)
    assert job.state == "done" and "Standard" not in job.message
    assert made(context) == []


def test_the_notebook_reads_the_standard_format(context: ApplicationContext, program: Path) -> None:
    from forge.lab import projects

    mine, _ = start(context, 1, 2)
    project = projects.initialize(context.paths, "ideas")
    mine.data.downloads.notebook = get_data.make_notebook(context, mine.data.store)
    more = {"then": "notebook", "project": project.id, "confirmed": True}
    job = ordered(mine, 1, 2, **more)
    text = (project.directory / "notebooks" / job.notebook).read_text()
    assert f'data("{NAME}", start="2026-03-01", end="2026-03-03")' in text
    assert "Only the Original has" in text
    compile(text, "notebook", "exec")
    job = ordered(mine, 1, 2, **more, editor="jupyter", standard=False)
    text = (project.directory / "notebooks" / job.notebook).read_text()
    assert f'data(\\"{NAME}\\"' not in text


@pytest.mark.skipif("FINTHESIS_ADAPTERS_TEST" not in os.environ, reason="needs the real program")
def test_the_real_program_gives_the_same_trades(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FINTHESIS_ADAPTERS", os.environ["FINTHESIS_ADAPTERS_TEST"])
    mine, _ = start(context, 1, 2)
    job = ordered(mine, 1, 2, confirmed=True)
    assert job.state == "done", job.message
    found = data(NAME, start="2026-03-01", end="2026-03-02", paths=context.paths).collect()
    assert found.height and set(found["market"].cast(pl.String)) == {"binance:spot:ABCUSDT"}
    assert found["event_time"].dt.date().unique().to_list() == [date(2026, 3, 1)]
    assert left_over(context) == []
