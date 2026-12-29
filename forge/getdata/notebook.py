"""The notebook that opens downloaded original files. It only reads them.

One day is loaded first: a month can be more than memory holds. Column names are
each source's own; for files without a heading row they are added here, from the
source's documentation, never to the file.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from forge.lab import editors, projects

from .more import notebooks as more
from .targets import NAMES, DataTarget, SourceTarget

# https://github.com/binance/binance-public-data
_BINANCE_FUTURES = ["trade_id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]
_BINANCE_SPOT = [*_BINANCE_FUTURES, "is_best_match"]
_BINANCE_BARS = [
    *["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume"],
    *["count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"],
]
# https://www.gate.com/announcements/article/21688
_GATE_SPOT = ["timestamp", "dealid", "price", "amount", "side"]
_GATE_FUTURES = ["timestamp", "dealid", "price", "size"]
_GATE_SPOT_BOOK = ["timestamp", "side", "action", "price", "amount", "begin_id", "merged"]
_GATE_FUTURES_BOOK = ["timestamp", "action", "price", "size", "begin_id", "merged"]

_HEAD = """# Data exactly as each source gave it. Column names are the source's own.
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl


def files_of(folder, day=None):
    \"\"\"The original files of one UTC day, or of the whole dataset, oldest first.\"\"\"
    folder = Path(folder)
    try:
        # FinThesis notes which files were read, so a later run can say what changed.
        from forge.datastore.reads import day_files
    except ImportError:
        pass
    else:
        if (same := day_files(folder, day)) is not None:
            return same
    dataset = json.loads((folder / "dataset.json").read_text())
    latest = max(dataset["versions"], key=lambda version: version["version"])
    found = [file for file in latest["files"] if not file.get("deleted")]
    if day is not None:
        start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 10**9
        end = start + 86_400 * 10**9
        found = [
            file
            for file in found
            if file.get("start_time") is None
            or (file["start_time"] < end and file["end_time"] >= start)
        ]
    if not found:
        raise ValueError(f"There is no file for {day or 'this dataset'} in {folder}.")
    found.sort(key=lambda file: (file.get("start_time") or 0, file["path"]))
    return [folder / file["path"] for file in found]"""

_TABLES = '''import gzip
import io
import zipfile


def one_day(folder, day, time, columns=None, instrument=None):
    """The rows of one UTC day."""
    start = datetime(day.year, day.month, day.day, tzinfo=UTC)
    frames = []
    for path in files_of(folder, day):
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                raw = archive.read(archive.namelist()[0])
        else:
            raw = gzip.decompress(path.read_bytes())
        headed = not raw[:1].isdigit()
        frame = pl.read_csv(
            io.BytesIO(raw),
            has_header=headed,
            new_columns=None if headed else columns,
            infer_schema_length=None,
        )
        if frame.height:
            if frame[time].dtype == pl.String:
                moments = pl.col(time).str.to_datetime(time_zone="UTC")
                frame = frame.filter(moments.is_between(start, start + timedelta(days=1), "left"))
            else:
                # Sources count in seconds, milliseconds or microseconds.
                now = frame[time].max()
                unit = 1 if now < 1e11 else 1e3 if now < 1e14 else 1e6
                first = start.timestamp() * unit
                frame = frame.filter(
                    (pl.col(time) >= first) & (pl.col(time) < first + 86_400 * unit)
                )
        if instrument:
            frame = frame.filter(pl.col("instrument_name") == instrument)
        frames.append(frame)
    return pl.concat(frames, how="diagonal_relaxed")'''

_ALPACA = '''def alpaca_events(folder, first, last):
    """Splits and dividends of these days, by ex-date, from Alpaca's answers."""
    events = {}
    for path in files_of(folder):
        if not path.name.startswith("actions_"):
            continue
        for kind, rows in (json.loads(path.read_text()).get("corporate_actions") or {}).items():
            for row in rows:
                day = str(row.get("ex_date") or "")
                if not first.isoformat() <= day <= last.isoformat():
                    continue
                said = kind.rstrip("s").replace("_", " ")
                if "old_rate" in row:
                    said += f" {row['new_rate']} for {row['old_rate']}"
                elif "rate" in row:
                    said += f" {row['rate']}"
                events.setdefault(day, {})[row.get("id")] = said
    return {day: ", ".join(found.values()) for day, found in events.items()}


def alpaca_rows(folder, day, kind):
    """Alpaca's trades or quotes of one UTC day, from the answers as they were sent."""
    frames = []
    for path in files_of(folder, day):
        found = json.loads(path.read_text()).get(kind) or {}
        rows = [row for some in found.values() for row in some if row["t"][:10] == day.isoformat()]
        if rows:
            frames.append(pl.DataFrame(rows, infer_schema_length=None))
    return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()


def alpaca_bars(folder, first, last):
    """Alpaca's bars of these UTC days, from the answers as they were sent."""
    bars = {}
    for number in range((last - first).days + 1):
        day = first + timedelta(days=number)
        try:
            paths = files_of(folder, day)
        except ValueError:
            continue
        for path in paths:
            for found in (json.loads(path.read_text()).get("bars") or {}).values():
                for bar in found:
                    if bar["t"][:10] == day.isoformat():
                        bars[bar["t"]] = bar
    table = pl.DataFrame([bars[t] for t in sorted(bars)], infer_schema_length=None)
    events = alpaca_events(folder, first, last) if bars else {}
    if events:
        # A column of FinThesis's own: the reason a price may jump on that day.
        on_day = [events.get(t[:10]) for t in table["t"]]
        table = table.with_columns(pl.Series("split_or_dividend", on_day, dtype=pl.String))
    return table'''

_JSON_BOOK = '''import io
import tarfile
import zipfile


def messages(folder, day):
    """Every order book message of one day, as the source wrote it, one at a time."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000
    for path in files_of(folder, day):
        if path.name.endswith(".tar.gz"):
            with tarfile.open(path, "r|gz") as archive:
                for member in archive:
                    for line in archive.extractfile(member):
                        message = json.loads(line)
                        if start <= int(message["ts"]) < start + 86_400_000:
                            yield message
        else:
            with zipfile.ZipFile(path) as archive, archive.open(archive.namelist()[0]) as lines:
                for line in io.TextIOWrapper(lines, "utf-8"):
                    message = json.loads(line)
                    if start <= int(message["ts"]) < start + 86_400_000:
                        yield message


def first_book(folder, day):
    """The first whole book of the day. Later messages only change it."""
    for message in messages(folder, day):
        if "snapshot" in (message.get("type"), message.get("action")):
            book = message.get("data", message)
            return pl.DataFrame(
                [
                    {"side": side, "price": float(level[0]), "size": float(level[1])}
                    for side, key in (("ask", "a"), ("bid", "b"))
                    for level in book.get(key, book.get(side_name(key), []))
                ]
            )
    raise ValueError("No whole book was found on this day.")


def side_name(key):
    return {"a": "asks", "b": "bids"}[key]'''

_SHEET_BOOK = '''import io
import zipfile
from xml.etree import ElementTree


def rows(folder, day):
    """Bitget's order books are spreadsheets: one book a row, read one at a time."""
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    space = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    for path in files_of(folder, day):
        with zipfile.ZipFile(path) as archive:
            inside = io.BytesIO(archive.read(archive.namelist()[0]))
        with zipfile.ZipFile(inside) as book, book.open("xl/worksheets/sheet1.xml") as sheet:
            names = None
            for _, row in ElementTree.iterparse(sheet):
                if row.tag != space + "row":
                    continue
                values = ["".join(cell.itertext()) for cell in row.findall(space + "c")]
                row.clear()
                if names is None:
                    names = values
                    continue
                found = dict(zip(names, values))
                if start <= float(found["timestamp"]) < start + 86_400:
                    yield found


def first_sheet_book(folder, day):
    """The first book of the day."""
    for row in rows(folder, day):
        return pl.DataFrame(
            [
                {"side": side, "price": float(price), "size": float(size)}
                for side, key in (("ask", "asks"), ("bid", "bids"))
                for price, size in json.loads(row[key])
            ]
        )
    raise ValueError("No book was found on this day.")'''

_HOUR_BOOK = '''import gzip


def first_hour_book(folder, day, names):
    """The whole book at the start of the day: the rows marked set in its first hour file."""
    frame = pl.read_csv(
        gzip.decompress(files_of(folder, day)[0].read_bytes()),
        has_header=False,
        new_columns=names,
        infer_schema_length=None,
    )
    return frame.filter(pl.col("action") == "set")'''


_EVERY_DAY = '''def every_day(read, first, last, time, **wanted):
    """These columns of every row, by its UTC time. Days without a file are left out."""
    parts = []
    for number in range((last - first).days + 1):
        try:
            frame = read(first + timedelta(days=number))
        except ValueError:
            continue
        if not frame.height:
            continue
        if frame[time].dtype == pl.String:
            moment = pl.col(time).str.to_datetime(time_unit="us", time_zone="UTC")
        else:
            # Sources count in seconds, milliseconds or microseconds.
            now = frame[time].max()
            scale = 1_000_000 if now < 1e11 else 1_000 if now < 1e14 else 1
            moment = pl.from_epoch(pl.col(time).cast(pl.Int64) * scale, time_unit="us")
            moment = moment.dt.replace_time_zone("UTC")
        columns = [pl.col(c).cast(pl.Float64, strict=False).alias(n) for n, c in wanted.items()]
        parts.append(frame.select(moment.alias("time"), *columns))
    if not parts:
        raise ValueError(f"There is no data from {first} to {last}.")
    return pl.concat(parts).unique("time").sort("time")'''

_COMPARE = '''def side_by_side(prices):
    """Only the moments that every one has a bar for, each price starting at 100."""
    together = None
    for name, frame in prices.items():
        frame = frame.rename({"close": name})
        together = frame if together is None else together.join(frame, on="time", how="inner")
    if not together.height:
        raise ValueError("These have no bar at the same moment, so they cannot be compared.")
    together = together.sort("time")
    return together.with_columns(pl.col(name) / pl.col(name).first() * 100 for name in prices)'''


@dataclass(frozen=True)
class Source:
    """One dataset the notebook opens."""

    target: DataTarget | SourceTarget
    folder: Path
    first: date
    last: date
    data: str = "trades"


@dataclass(frozen=True)
class _Cell:
    helper: str
    function: str
    variable: str
    day: str
    code: str
    # The call alone, with ``day`` as the name of its day.
    call: str


def _call(source: Source, number: int) -> _Cell:
    if source.target.source == "databento":
        return _databento(source, number)
    if isinstance(source.target, SourceTarget):
        return _Cell(
            *more.cell(source.target, source.data, source.folder, source.first, source.last, number)
        )
    if source.target.source == "alpaca":
        return _alpaca(source, number)
    target, data = source.target, source.data
    family = data.partition("-")[0]
    variable = f"{re.sub(r'[^a-z0-9]', '_', data)}_{number}"
    day_name = f"day_{number}"
    where = [repr(str(source.folder)), day_name]
    notes = [f"# {NAMES[target.source]} {target.symbol}, {target.type}: {data}."]
    helper, function = _TABLES, "one_day"
    if data == "order-book" and target.source in ("bybit", "okx"):
        helper, function = _JSON_BOOK, "first_book"
        notes.append("# messages(folder, day) gives every change, one at a time.")
    elif data == "order-book" and target.source == "bitget":
        helper, function = _SHEET_BOOK, "first_sheet_book"
        notes.append("# rows(folder, day) gives every book, one at a time.")
    elif data == "order-book" and target.source == "gateio":
        helper, function = _HOUR_BOOK, "first_hour_book"
        spot = target.category == "spot"
        where.append(json.dumps(_GATE_SPOT_BOOK if spot else _GATE_FUTURES_BOOK))
        notes.append("# One file an hour. action set is the whole book; take and make change it.")
        if spot:
            notes.append("# side: 1 is an ask, 2 a bid.")
    else:
        time, columns = _table(target, data, notes)
        where.append(repr(time))
        if columns:
            where.append(f"columns={json.dumps(columns)}")
    if target.family:
        notes.append(f"# {target.family}")
        if target.source == "okx" and target.symbol.count("-") > 1 and function == "one_day":
            where.append(f"instrument={target.symbol!r}")
    day = source.first
    call = f"{function}({', '.join(where)})"
    lines = [
        *notes,
        f"# Downloaded {source.first} to {source.last}. Change the day to load another.",
        f"{day_name} = date({day.year}, {day.month}, {day.day})",
        f"{variable} = {call}",
    ]
    if function == "one_day" and family != "funding":
        week = call.replace(day_name, f"{day_name} + timedelta(days=n)")
        lines.append("# Several days, if they fit in memory:")
        lines.append(f"# {variable} = pl.concat([{week} for n in range(7)])")
    lines.append(variable if family == "order" else f"{variable}.head()")
    return _Cell(helper, function, variable, day_name, "\n".join(lines), call)


def _table(target: DataTarget, data: str, notes: list[str]) -> tuple[str, list[str] | None]:
    """The time column of a table, and the names to add when it has no heading row."""
    family = data.partition("-")[0]
    spot = target.category == "spot"
    if target.source == "binance":
        if family in ("bars", "mark", "index"):
            return "open_time", _BINANCE_BARS
        if family == "funding":
            return "calc_time", None
        if family == "open":
            return "create_time", None
        if family == "quotes":
            return "transaction_time", None
        return "time", _BINANCE_SPOT if spot else _BINANCE_FUTURES
    if target.source == "okx":
        if family == "funding":
            return "funding_time", None
        return ("open_time" if family == "bars" else "created_time"), None
    if target.source == "gateio":
        notes.append("# Gate.io gives whole months.")
        if spot:
            notes.append("# side: 1 is a sell, 2 a buy.")
            return "timestamp", _GATE_SPOT
        notes.append("# Gate.io does not say here what a negative size means.")
        return "timestamp", _GATE_FUTURES
    return "timestamp", None


def time_column(target: DataTarget, data: str) -> str:
    return _table(target, data, [])[0]


def columns(target: DataTarget, data: str) -> list[str]:
    """The names of a table without a heading row, or nothing."""
    if target.source == "alpaca":
        return []
    if data == "order-book" and target.source == "gateio":
        return _GATE_SPOT_BOOK if target.category == "spot" else _GATE_FUTURES_BOOK
    return _table(target, data, [])[1] or []


_DATABENTO = '''import databento as db
import matplotlib  # noqa: F401  (draws the chart)
import pandas as pd


def databento_rows(folder, day):
    """Databento's records of one UTC day, read with its own package. No key, no request."""
    frames = [db.DBNStore.from_file(path).to_df() for path in files_of(folder, day)]
    return pd.concat(frames) if frames else pd.DataFrame()'''


def _databento(source: Source, number: int) -> _Cell:
    variable, day_name = f"databento_{number}", f"day_{number}"
    first = source.first
    call = f"databento_rows({str(source.folder)!r}, {day_name})"
    lines = [
        "# Your agreement with Databento applies. Do not share or publish this data.",
        "# Times are UTC, to the nanosecond. ts_recv is when Databento received a record,",
        "# ts_event when the exchange says it happened. symbol is the contract's own name.",
        "# A front contract changes to the next one over time, so its price jumps then.",
        "# Databento calls a day degraded when part of it may be wrong or missing.",
        "# One day at a time: years at once can fill the memory.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {call}",
        f"price_{number} = [c for c in ('close', 'price', 'bid_px_00') if c in {variable}]",
        f"if price_{number}:",
        f"    {variable}[price_{number}[0]].plot(figsize=(9, 3))",
        f"{variable}.head()",
    ]
    return _Cell(_DATABENTO, "databento_rows", variable, day_name, "\n".join(lines), call)


def _alpaca(source: Source, number: int) -> _Cell:
    family = source.data.partition("-")[0]
    variable, day_name = f"{family}_{number}", f"day_{number}"
    first, last = source.first, source.last
    head = [
        "# For your own research only. Do not share or publish this data.",
        "# Works with Alpaca: https://alpaca.markets",
    ]
    if family == "bars":
        function = "alpaca_bars"
        call = (
            f"alpaca_bars({str(source.folder)!r}, {day_name}, "
            f"date({last.year}, {last.month}, {last.day}))"
        )
        notes = [f"# {source.target.symbol}: {source.data}. Times are UTC; volume is in shares."]
    else:
        function = "alpaca_rows"
        call = f"alpaca_rows({str(source.folder)!r}, {day_name}, {family!r})"
        notes = [f"# {source.target.symbol}: every {family[:-1]} of the whole market, one UTC day."]
        notes += (
            ["# p is the price, s the shares, x the exchange, c the condition codes."]
            if family == "trades"
            else [
                "# bp and ap are the best buy and sell price; bs and as their sizes, in shares",
                "# from 3 November 2025 and in round lots (mostly 100 shares) before.",
            ]
        )
    lines = [
        *head,
        *notes,
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {call}",
        variable if family == "bars" else f"{variable}.head()",
    ]
    return _Cell(_ALPACA, function, variable, day_name, "\n".join(lines), call)


# What a bar's time and closing price are called.
_CLOSES = {
    "binance": ("open_time", "close"),
    "okx": ("open_time", "close"),
    "alpaca": ("t", "c"),
}


def can_compare(source: Source) -> bool:
    return source.target.source in _CLOSES and source.data.startswith("bars-")


def _any_day(source: Source, cell: _Cell) -> str:
    """The call that reads one day, with ``day`` as the name of its day."""
    if source.target.source == "alpaca" and source.data.startswith("bars"):
        return f"alpaca_bars({str(source.folder)!r}, day, day)"
    return re.sub(rf"\b{cell.day}\b", "day", cell.call)


def _compare(sources: Sequence[Source], cells: Sequence[_Cell]) -> str:
    """The prices of several instruments on one chart. The only cell that reads every day."""
    entries: list[str] = []
    for number, (source, cell) in enumerate(zip(sources, cells, strict=True), 1):
        target = source.target
        time, close = _CLOSES[target.source]
        call = _any_day(source, cell)
        first, last = source.first, source.last
        name = f"{target.symbol} {target.type}, {NAMES[target.source]}"
        if any(other.target == target for other in sources[: number - 1]):
            name += f" ({number})"
        entries.append(
            f"    {json.dumps(name, ensure_ascii=False)}: every_day(\n"
            f"        lambda day: {call},\n"
            f"        date({first.year}, {first.month}, {first.day}),\n"
            f"        date({last.year}, {last.month}, {last.day}),\n"
            f"        {time!r},\n"
            f"        close={close!r},\n"
            "    ),"
        )
    return "\n".join(
        [
            "# Every price starts at 100, so 110 means 10 percent higher than at the start.",
            "prices = {",
            *entries,
            "}",
            "compared = side_by_side(prices)",
            "for _name, _frame in prices.items():",
            '    print(f"{_name}: {_frame.height:,} bars, {compared.height:,} of them compared")',
            "if any(compared.height < 0.9 * _frame.height for _frame in prices.values()):",
            "    print(",
            '        "Some of these markets are closed, or have no bar, while others trade. "',
            '        "Only moments that all of them have are drawn. A move while one was closed "',
            '        "shows at its next bar."',
            "    )",
            "_figure, _axes = plt.subplots(figsize=(10, 5))",
            "for _name in prices:",
            '    _axes.plot(compared["time"], compared[_name], label=_name, linewidth=1.2)',
            '_axes.axhline(100, color="grey", linewidth=0.8)',
            '_axes.set_ylabel("Price, starting at 100")',
            '_axes.set_xlabel("Time (UTC)")',
            "_axes.legend()",
            "_figure.autofmt_xdate()",
            "_figure",
        ]
    )


def content(editor: editors.Editor, sources: Sequence[Source], *, compare: bool = False) -> str:
    cells = [_call(source, number) for number, source in enumerate(sources, 1)]
    both = [(s, c) for s, c in zip(sources, cells, strict=True) if can_compare(s)]
    chart = _compare(*zip(*both, strict=True)) if compare and len(both) > 1 else ""
    # Each way of reading is written once, in a cell of its own.
    helpers = dict.fromkeys(cell.helper for cell in cells)
    if editor == "marimo":
        return _marimo(list(helpers), cells, chart)
    texts = [_HEAD, *helpers, *(cell.code for cell in cells)]
    if chart:
        # The figure draws itself in Jupyter; showing it as well would draw it twice.
        shown = chart.removesuffix("\n_figure")
        helper = f"{_EVERY_DAY}\n\n\n{_COMPARE}"
        texts += [f"import matplotlib.pyplot as plt\n\n\n{helper}", shown]
    notebook: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [
            {
                "id": f"cell-{index}",
                "cell_type": "code",
                "metadata": {},
                "source": text,
                "execution_count": None,
                "outputs": [],
            }
            for index, text in enumerate(texts)
        ],
    }
    return json.dumps(notebook, indent=2) + "\n"


def reading(sources: Sequence[Source]) -> tuple[list[str], list[str]]:
    """For a notebook with cells of its own: the cells that read, and for each source
    the call that gives any ``day`` of it."""
    cells = [_call(source, number) for number, source in enumerate(sources, 1)]
    helpers = dict.fromkeys(cell.helper for cell in cells)
    calls = [_any_day(source, cell) for source, cell in zip(sources, cells, strict=True)]
    return [_HEAD, *helpers, _EVERY_DAY], calls


def loader(source: Source, text: str) -> tuple[str, str, str]:
    """One cell for a notebook that exists: its code, its variable and its function.

    Everything it needs is inside the function, so that no name in the notebook,
    ``text``, is changed.
    """
    number = 1
    while (
        re.search(rf"\b(read_)?{re.sub(r'[^a-z0-9]', '_', source.data)}_{number}\b", text)
        or (
            source.target.source == "alpaca"
            and re.search(rf"\b(read_)?{source.data.partition('-')[0]}_{number}\b", text)
        )
        or (
            source.target.source == "databento"
            and re.search(rf"\b(read_)?databento_{number}\b", text)
        )
    ):
        number += 1
    cell = _call(source, number)
    notes = [line for line in cell.code.splitlines() if line.startswith("#")]
    # A source with rules says them whole, wherever its data is loaded.
    if source.target.source not in ("massive", "kalshi"):
        notes = notes[:2]
    function, first = f"read_{cell.variable}", source.first
    # A Kalshi market is read whole: there is no day to choose.
    by_day = source.target.source != "kalshi"
    day = f"_date({first.year}, {first.month}, {first.day})" if by_day else ""
    said = (
        f"# Downloaded {source.first} to {source.last}. Change the day to load another."
        if by_day
        else f"# Downloaded {source.first} to {source.last}."
    )
    code = "\n".join(
        [
            "from datetime import date as _date",
            "",
            "",
            *notes,
            f"def {function}({cell.day if by_day else ''}):",
            _indented(_HEAD + "\n\n" + cell.helper + f"\n\nreturn {cell.call}").rstrip("\n"),
            "",
            "",
            said,
            f"{cell.variable} = {function}({day})",
            cell.variable,
        ]
    )
    return code, cell.variable, function


def single(editor: editors.Editor, code: str, names: str) -> str:
    """A notebook of one cell."""
    if editor == "marimo":
        *lines, shown = code.splitlines()
        body = _indented("\n".join([*lines, shown]))
        return (
            "import marimo\n\napp = marimo.App()\n\n\n"
            f"@app.cell\ndef _():\n{body}    return ({names})\n\n\n"
            'if __name__ == "__main__":\n    app.run()\n'
        )
    cell: dict[str, object] = {
        "id": "source",
        "cell_type": "code",
        "metadata": {},
        "source": code,
        "execution_count": None,
        "outputs": [],
    }
    notebook: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [cell],
    }
    return json.dumps(notebook, indent=2) + "\n"


def _indented(text: str) -> str:
    return "".join(f"    {line}\n" if line else "\n" for line in text.splitlines())


# What the helper cells give the others.
_GIVEN = {
    _TABLES: ["one_day"],
    _JSON_BOOK: ["first_book", "messages"],
    _SHEET_BOOK: ["first_sheet_book", "rows"],
    _HOUR_BOOK: ["first_hour_book"],
    _ALPACA: ["alpaca_bars", "alpaca_events", "alpaca_rows"],
    _DATABENTO: ["databento_rows"],
    **more.GIVEN,
}


def _marimo(helpers: list[str], cells: list[_Cell], chart: str = "") -> str:
    """Marimo allows a name in one cell only, so what a helper imports stays private."""
    parts = ["import marimo\n\napp = marimo.App()\n"]
    shared = ["UTC", "Path", "date", "datetime", "files_of", "json", "pl", "timedelta"]
    parts.append(f"\n@app.cell\ndef _():\n{_indented(_HEAD)}    return ({', '.join(shared)})\n")
    for helper in helpers:
        text = re.sub(r"\b(gzip|io|zipfile|tarfile|ElementTree|side_name)\b", r"_\1", helper)
        text = re.sub(r"^import _(\w+)$", r"import \1 as _\1", text, flags=re.M)
        text = text.replace(
            "from xml.etree import _ElementTree",
            "from xml.etree import ElementTree as _ElementTree",
        )
        given = ", ".join(_GIVEN[helper])
        wanted = "UTC, datetime, files_of, json, pl, timedelta"
        parts.append(f"\n@app.cell\ndef _({wanted}):\n{_indented(text)}    return ({given},)\n")
    for cell in cells:
        parts.append(
            f"\n@app.cell\ndef _(date, {cell.function}, pl, timedelta):\n{_indented(cell.code)}"
            f"    return ({cell.day}, {cell.variable})\n"
        )
    if chart:
        parts.append(
            "\n@app.cell\ndef _(pl, timedelta):\n    import matplotlib.pyplot as plt\n\n"
            f"{_indented(_EVERY_DAY)}\n\n{_indented(_COMPARE)}"
            "    return every_day, plt, side_by_side\n"
        )
        readers = ", ".join(sorted({cell.function for cell in cells if cell.function in chart}))
        parts.append(
            f"\n@app.cell\ndef _(date, every_day, plt, {readers}, side_by_side):\n"
            f"{_indented(chart)}    return compared, prices\n"
        )
    return "\n".join(parts) + '\n\nif __name__ == "__main__":\n    app.run()\n'
