"""My data opens what the sources with their own page sent, like any other data."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from forge.getdata import notebook
from forge.getdata.more import kalshi as kalshi_source
from forge.getdata.more import massive as massive_source
from forge.getdata.targets import SourceTarget
from forge.studio.my_dataset import reads_as, target_of

from .more_sources import context, run
from .test_lighter import FIRST, NAME, SECOND, SOL, Bucket


def test_a_dataset_says_how_it_is_read(tmp_path: Path) -> None:
    ctx = context(tmp_path, httpx.MockTransport(Bucket(FIRST, SECOND)))
    run(ctx, SOL, "trades", FIRST, SECOND)
    dataset = ctx.data.load(NAME, "raw")
    assert reads_as(dataset) == (SOL, "trades")
    # Its days are asked for on the page of the source, not here.
    assert target_of(dataset) is None

    source = notebook.Source(SOL, ctx.data.folder("raw", NAME), FIRST, SECOND, "trades")
    code, variable, function = notebook.loader(source, "")
    names: dict[str, object] = {}
    exec(code, names)
    assert (variable, function) == ("trades_1", "read_trades_1")
    frame = names[variable]
    assert frame["price_scaled"].to_list() == [214.683, 214.684]  # pyright: ignore[reportIndexIssue, reportUnknownMemberType]


def test_the_ruled_sources_open_from_one_cell(tmp_path: Path) -> None:
    """Massive and Kalshi: the rules go with the cell, and the cell reads the answers."""
    massive = SourceTarget(source="massive", type="stock", symbol="AAPL", base="AAPL")
    kalshi = SourceTarget(source="kalshi", type="event", symbol="KXABC-26")
    bar = {"t": 1772461800000, "o": 1, "h": 2, "l": 1, "c": 2, "v": 5}
    candle = {
        "end_period_ts": 1772461800,
        "price": {"close_dollars": "0.56"},
        "yes_bid": {"close_dollars": "0.55"},
        "yes_ask": {"close_dollars": "0.57"},
        "volume_fp": "3.00",
    }
    day = date(2026, 3, 2)
    cases: list[tuple[SourceTarget, str, dict[str, Any]]] = [
        (massive, "bars-1h", {"2026-03-02_a": {"results": [bar]}}),
        (kalshi, "bars-1h", {"a-market": {"market": {}}, "b": {"candlesticks": [candle]}}),
    ]
    for target, data, answers in cases:
        folder = tmp_path / target.source
        folder.mkdir()
        files: list[dict[str, str]] = []
        for key, answer in answers.items():
            (folder / f"{key}.json").write_text(json.dumps(answer))
            files.append({"path": f"{key}.json", "key": key})
        (folder / "dataset.json").write_text(
            json.dumps({"versions": [{"version": 1, "files": files}]})
        )
        source = notebook.Source(target, folder, day, day, data)
        code, variable, _ = notebook.loader(source, "")
        names: dict[str, Any] = {}
        exec(code, names)
        assert names[variable].height == 1, target.source
        terms = {"massive": massive_source.TERMS, "kalshi": kalshi_source.TERMS}[target.source]
        said = " ".join(line[2:] for line in code.splitlines() if line.startswith("# "))
        assert terms in said
