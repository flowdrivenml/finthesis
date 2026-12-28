"""The questions run on invented data, where the answer is known beforehand."""

import importlib.util
import io
import json
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from forge.getdata import catalogue, engine, inside, notebook, questions
from forge.getdata.targets import DataTarget
from forge.shared.errors import FinThesisError

FIRST = date(2026, 1, 1)
DAYS = 200
# The charts are drawn in memory here, which matplotlib remarks on.
pytestmark = pytest.mark.filterwarnings("ignore:FigureCanvasAgg")


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Charts are drawn in memory. A window would wait for someone to close it."""
    monkeypatch.setenv("MPLBACKEND", "Agg")
    pytest.importorskip("matplotlib").use("Agg")


def target(source: str = "binance", type: str = "perpetual", category: str = "") -> DataTarget:
    symbol = {"okx": "ABC-USDT-SWAP", "alpaca": "ABC"}.get(source, "ABCUSDT")
    category = category or {"spot": "spot", "stock": "stock"}.get(type, "linear")
    return DataTarget.model_validate(
        {"source": source, "type": type, "category": category, "symbol": symbol}
        | {"base": "ABC", "quote": "USDT"}
    )


def write(folder: Path, files: dict[str, tuple[date, date, str]], suffix: str = "zip") -> Path:
    folder.mkdir(parents=True)
    said: list[dict[str, object]] = []
    for name, (first, last, text) in files.items():
        if suffix == "zip":
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(f"{name}.csv", text)
            (folder / f"{name}.zip").write_bytes(out.getvalue())
        else:
            (folder / f"{name}.json").write_text(text)
        end = engine.nanoseconds(engine.moment(last + timedelta(days=1))) - 1
        start = engine.nanoseconds(engine.moment(first))
        said.append({"path": f"{name}.{suffix}", "start_time": start, "end_time": end})
    (folder / "dataset.json").write_text(json.dumps({"versions": [{"version": 1, "files": said}]}))
    return folder


def stamp(day: date, hour: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp()) * 1000


def made(
    root: Path,
    moves: np.ndarray[Any, Any],
    paid: np.ndarray[Any, Any] | None = None,
    busy: int | None = None,
    source: str = "binance",
    type: str = "perpetual",
) -> list[notebook.Source]:
    """Hourly bars whose daily closes make these moves, and funding three times a day."""
    rng = np.random.default_rng(3)
    asked = target(source, type)
    price, bars = 100.0, dict[str, tuple[date, date, str]]()
    days = [FIRST + timedelta(days=n) for n in range(len(moves))]
    for day, move in zip(days, moves, strict=True):
        before, price = price, price * (1 + float(move))
        lines: list[str] = []
        sent: list[dict[str, object]] = []
        for hour in range(24):
            close = before + (price - before) * (hour + 1) / 24
            traded = rng.uniform(80, 120) * (3 if hour == busy else 1)
            at = stamp(day, hour)
            if source == "binance":
                lines.append(f"{at},1,1,1,{close},5,{at},{traded},1,1,1,0")
            else:
                lines.append(f"ABC-USDT-SWAP,1,1,1,{close},5,5,{traded},{at},1")
            sent.append({"t": f"{day}T{hour:02}:00:00Z", "c": close, "v": traded})
        head = (
            ""
            if source == "binance"
            else ("instrument_name,open,high,low,close,vol,vol_ccy,vol_quote,open_time,confirm\n")
        )
        text = (
            json.dumps({"bars": {"ABC": sent}}) if source == "alpaca" else head + "\n".join(lines)
        )
        bars[f"bars-{day}"] = (day, day, text)
    suffix = "json" if source == "alpaca" else "zip"
    last = days[-1]
    found = [notebook.Source(asked, write(root / "bars", bars, suffix), FIRST, last, "bars-1h")]
    if paid is not None:
        months: dict[str, list[str]] = {}
        for day, rate in zip(days, paid, strict=True):
            for hour in (0, 8, 16):
                row = (
                    f"{stamp(day, hour) + 3},8,{rate / 3}"
                    if source == "binance"
                    else f"ABC-USDT-SWAP,{rate / 3},{stamp(day, hour) + 3}"
                )
                months.setdefault(f"{day:%Y-%m}", []).append(row)
        head = (
            "calc_time,funding_interval_hours,last_funding_rate\n"
            if source == "binance"
            else "instrument_name,funding_rate,funding_time\n"
        )
        files = {
            f"funding-{month}": (
                date.fromisoformat(f"{month}-01"),
                (date.fromisoformat(f"{month}-01") + timedelta(days=32)).replace(day=1)
                - timedelta(days=1),
                head + "\n".join(rows),
            )
            for month, rows in months.items()
        }
        folder = write(root / "funding", files)
        found.append(notebook.Source(asked, folder, FIRST, last, "funding"))
    return found


def answer(
    identity: str, sources: list[notebook.Source], capsys: pytest.CaptureFixture[str]
) -> str:
    """Every cell run in Jupyter's way; what they printed."""
    names: dict[str, Any] = {}
    began = time.monotonic()
    cells = json.loads(questions.content(identity, "jupyter", sources))["cells"]
    for cell in cells:
        if cell["cell_type"] == "code":
            exec(cell["source"], names)
    assert time.monotonic() - began < 60
    text = "\n".join(cell["source"] for cell in cells if cell["cell_type"] == "markdown")
    assert text.startswith("# ") and "What this does not show" in text
    return capsys.readouterr().out


def moves(seed: int, days: int = DAYS) -> np.ndarray[Any, Any]:
    return np.random.default_rng(seed).normal(0, 0.02, days)


def test_funding_when_there_is_a_link_and_when_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paid = np.random.default_rng(1).normal(0.0001, 0.0002, DAYS)
    linked = moves(2)
    linked[1:] -= paid[:-1] * 80  # High funding, and the next day falls.
    said = answer("funding", made(tmp_path / "a", linked, paid), capsys)
    assert "Answer: maybe." in said and "costs about 0.20%" in said
    assert "199 days with funding and a next day" in said
    said = answer("funding", made(tmp_path / "b", moves(2), paid), capsys)
    assert "Answer: no, not here." in said


def test_funding_of_the_same_day_is_not_taken_for_the_next(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paid = np.random.default_rng(1).normal(0.0001, 0.0002, DAYS)
    same_day = moves(2) - paid * 80
    said = answer("funding", made(tmp_path, same_day, paid), capsys)
    assert "Answer: no, not here." in said


def test_funding_that_never_changes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    said = answer("funding", made(tmp_path, moves(2), np.full(DAYS, 0.0003)), capsys)
    assert "Answer: this cannot be said." in said


def test_the_busiest_hour(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    said = answer("busiest", made(tmp_path / "a", moves(1), busy=14), capsys)
    assert "Answer: from 14:00 to 15:00, UTC." in said
    said = answer("busiest", made(tmp_path / "b", moves(1)), capsys)
    assert "Answer: no hour stands out." in said


def test_wild_days(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    waves = moves(4) * np.where(np.arange(DAYS) // 20 % 4 == 0, 4, 0.5)
    said = answer("wild-days", made(tmp_path / "a", waves), capsys)
    assert "Answer: yes, here they were." in said
    said = answer("wild-days", made(tmp_path / "b", moves(4)), capsys)
    assert "Answer: no, not clearly." in said
    said = answer("wild-days", made(tmp_path / "c", np.zeros(DAYS)), capsys)
    assert "Answer: this cannot be said." in said


@pytest.mark.parametrize("identity", [one.id for one in questions.every()])
@pytest.mark.parametrize("days", [1, 2, 10])
def test_too_little_data_is_said_and_no_answer_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], identity: str, days: int
) -> None:
    said = answer(identity, made(tmp_path, moves(1, days), np.full(days, 0.0001)), capsys)
    assert "Too little data" in said and "Answer" not in said


@pytest.mark.parametrize("source", ["okx", "alpaca"])
def test_the_other_sources(tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str) -> None:
    stock = source == "alpaca"
    paid = None if stock else np.random.default_rng(1).normal(0.0001, 0.0002, DAYS)
    kind = "stock" if stock else "perpetual"
    sources = made(tmp_path, moves(1), paid, busy=14, source=source, type=kind)
    said = answer("busiest", sources, capsys)
    # New York is five hours behind UTC in winter and four in summer.
    assert ("America/New_York" if stock else "from 14:00 to 15:00, UTC") in said
    assert "Answer:" in answer("wild-days", sources, capsys)
    if not stock:
        assert "Answer:" in answer("funding", sources, capsys)


@pytest.mark.parametrize("identity", [one.id for one in questions.every()])
def test_they_run_in_marimo(tmp_path: Path, identity: str) -> None:
    pytest.importorskip("marimo")
    paid = np.random.default_rng(1).normal(0.0001, 0.0002, DAYS)
    file = tmp_path / "question.py"
    file.write_text(questions.content(identity, "marimo", made(tmp_path / "d", moves(1), paid)))
    spec = importlib.util.spec_from_file_location("question", file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, found = module.app.run()
    assert found["bars"].height == DAYS * 24


def test_missing_data_is_named() -> None:
    bars = notebook.Source(target(), Path("x"), FIRST, FIRST, "bars-1h")
    with pytest.raises(FinThesisError, match="needs funding rates, and there are none"):
        questions.content("funding", "jupyter", [bars])
    with pytest.raises(FinThesisError, match="no such question"):
        questions.content("nothing", "jupyter", [bars])


def test_which_instruments_have_which_questions() -> None:
    def ids(source: str, type: str = "perpetual") -> list[str]:
        return [one.id for one in questions.for_target(target(source, type))]

    assert ids("binance") == ids("okx") == ["funding", "busiest", "wild-days"]
    assert ids("binance", "spot") == ids("alpaca", "stock") == ["busiest", "wild-days"]
    # No bars there, so nothing can be asked.
    assert ids("bybit") == ids("gateio") == []


def test_the_columns_are_the_described_ones() -> None:
    for where, data in ((questions._BARS, "bars-1h"), (questions._FUNDING, "funding")):  # pyright: ignore[reportPrivateUsage]
        for source, (when, columns) in where.items():
            asked = target(source, "stock" if source == "alpaca" else "perpetual")
            known = inside.meanings(inside.asked(asked, data))
            assert known[when].unit == "UTC"
            assert set(columns.values()) <= set(known)


def test_the_words_promise_nothing_and_kalshi_is_never_used() -> None:
    names = {kind.id for kind in catalogue.load().kinds}
    for one in questions.every():
        assert set(one.needs) <= names
        text = " ".join([one.ask, one.about, one.why, one.not_shown, *one.code]).lower()
        assert not any(word in text for word in ("profit", "guarantee", "kalshi", "easy money"))
        assert "Answer: no" in " ".join(one.code)
        assert one.not_shown.strip().startswith("- ")


@pytest.mark.parametrize(
    ("yesterday", "first", "last"),
    [
        (date(2026, 12, 27), date(2025, 12, 1), date(2026, 11, 30)),
        # The month that has just ended is not published everywhere yet.
        (date(2027, 1, 3), date(2025, 12, 1), date(2026, 11, 30)),
        (date(2027, 1, 20), date(2026, 1, 1), date(2026, 12, 31)),
        (date(2028, 3, 10), date(2027, 3, 1), date(2028, 2, 29)),
    ],
)
def test_twelve_whole_months(yesterday: date, first: date, last: date) -> None:
    assert questions.year(yesterday) == (first, last)
