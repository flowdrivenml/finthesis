"""The notebook that opens downloaded original files. It only reads them.

One day is loaded first: a month can be more than memory holds. Column names are
each source's own; for files without a heading row they are added here, from the
source's documentation, never to the file.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from forge.lab import editors, projects

from .targets import NAMES, Target

# https://github.com/binance/binance-public-data
_BINANCE_FUTURES = ["trade_id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]
_BINANCE_SPOT = [*_BINANCE_FUTURES, "is_best_match"]
# https://www.gate.com/announcements/article/21688
_GATE_SPOT = ["timestamp", "dealid", "price", "amount", "side"]
_GATE_FUTURES = ["timestamp", "dealid", "price", "size"]

_HELPERS = '''# Trades exactly as each source gave them. Column names are the source's own.
import gzip
import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl


def one_day(folder, day, time, columns=None, instrument=None):
    """The rows of one UTC day from the original files of a dataset."""
    folder = Path(folder)
    dataset = json.loads((folder / "dataset.json").read_text())
    latest = max(dataset["versions"], key=lambda version: version["version"])
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    end = start + 86_400
    frames = []
    for file in latest["files"]:
        first, last = file.get("start_time"), file.get("end_time")
        if first is not None and (first >= end * 10**9 or last < start * 10**9):
            continue
        path = folder / file["path"]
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
            # Sources count in seconds, milliseconds or microseconds.
            now = frame[time].max()
            unit = 1 if now < 1e11 else 1e3 if now < 1e14 else 1e6
            frame = frame.filter((pl.col(time) >= start * unit) & (pl.col(time) < end * unit))
        if instrument:
            frame = frame.filter(pl.col("instrument_name") == instrument)
        frames.append(frame)
    if not frames:
        raise ValueError(f"There is no file for {day} in {folder}.")
    return pl.concat(frames, how="diagonal_relaxed")'''


@dataclass(frozen=True)
class Source:
    """One dataset the notebook opens."""

    target: Target
    folder: Path
    first: date
    last: date


def _cell(source: Source, number: int) -> tuple[str, str]:
    target = source.target
    variable = f"trades_{number}"
    time = {"binance": "time", "okx": "created_time"}.get(target.source, "timestamp")
    columns: list[str] | None = None
    if target.source == "binance":
        columns = _BINANCE_SPOT if target.category == "spot" else _BINANCE_FUTURES
    elif target.source == "gateio":
        columns = _GATE_SPOT if target.category == "spot" else _GATE_FUTURES
    arguments = [repr(str(source.folder)), f"day_{number}", repr(time)]
    if columns:
        arguments.append(f"columns={json.dumps(columns)}")
    notes = [f"# {NAMES[target.source]} {target.symbol}, {target.type}."]
    if target.family:
        notes.append(f"# {target.family}")
        if target.source == "okx":
            arguments.append(f"instrument={target.symbol!r}")
    if target.source == "gateio":
        notes.append("# Gate.io gives whole months. side: 1 is a sell, 2 a buy.")
        if target.category != "spot":
            notes[-1] = "# Gate.io gives whole months. It does not say what a negative size means."
    day = source.first
    code = "\n".join(
        [
            *notes,
            f"# Downloaded {source.first} to {source.last}. Change the day to load another.",
            f"day_{number} = date({day.year}, {day.month}, {day.day})",
            f"{variable} = one_day({', '.join(arguments)})",
            f"{variable}.head()",
        ]
    )
    return code, f"day_{number}, {variable}"


def content(editor: editors.Editor, sources: Sequence[Source]) -> str:
    cells = [_cell(source, number) for number, source in enumerate(sources, 1)]
    if editor == "marimo":
        shared = "Path, UTC, date, datetime, gzip, io, json, one_day, pl, zipfile"
        parts = ["import marimo\n\napp = marimo.App()\n"]
        body = "".join(f"    {line}\n" if line else "\n" for line in _HELPERS.splitlines())
        parts.append(f"\n@app.cell\ndef _():\n{body}    return ({shared})\n")
        for code, names in cells:
            *lines, shown = code.splitlines()
            body = "".join(f"    {line}\n" for line in [*lines, shown])
            parts.append(f"\n@app.cell\ndef _(date, one_day):\n{body}    return ({names})\n")
        return "\n".join(parts) + '\n\nif __name__ == "__main__":\n    app.run()\n'
    notebook: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [
            {
                "id": f"cell-{index}",
                "cell_type": "code",
                "metadata": {},
                "source": code,
                "execution_count": None,
                "outputs": [],
            }
            for index, code in enumerate([_HELPERS, *(code for code, _ in cells)])
        ],
    }
    return json.dumps(notebook, indent=2) + "\n"
