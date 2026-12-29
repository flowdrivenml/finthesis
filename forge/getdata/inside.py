"""What is inside a source's files, before and after they are downloaded.

The words are in ``inside.toml``. Nothing here asks a source. Numbers that are not
certain are a lowest and a highest, from real files; what cannot be judged is None.
"""

from __future__ import annotations

import os
import re
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple, cast

from pydantic import BaseModel, Field

from forge.shared.switched_off import is_off

from .targets import DataTarget, SourceTarget

_STEPS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14_400, "1d": 86_400}
_ENDS = re.compile(r"-(1m|5m|15m|1h|4h|1d)\b")
# About what a table needs in memory for each byte of its file, while it is read.
_NEEDED = 2
# What a computer reads in a second or two.
_QUICK = 60_000_000
type Reads = Literal["day", "hour", "month", "stream", "part", "all"]


class Column(BaseModel):
    name: str
    # Empty when the source does not explain it.
    means: str = ""
    unit: str = ""
    example: str = ""
    # Its place among the important ones, from 1. 0 when it is not one of them.
    main: int = 0


class _File(BaseModel):
    source: str
    kinds: list[str]
    types: list[str] = []
    only: list[str] = []
    excluded: list[str] = Field(default=[], alias="not")
    package: str
    holds: str
    plain: str
    each: Literal["day", "month", "hour", "answer", "part"]
    row: str
    rows: int | Literal["bars"] | None = None
    opened: tuple[float, float] | None = None
    row_bytes: tuple[int, int] | None = None
    packed_row: tuple[float, float] | None = None
    reads: Reads
    gapless: bool = False
    unit: str
    spot_unit: str = ""
    columns: str
    checked: Literal["file", "docs", "none"]
    how: str
    source_checksum: bool = False
    traps: list[str] = []


class Inside(BaseModel):
    """One kind of file, in plain words."""

    package: str
    holds: str
    plain: str
    # One package for each of these.
    each: Literal["day", "month", "hour", "answer", "part"]
    row: str
    # In one package, when that is certain.
    rows: int | None
    columns: list[Column]
    # How the time column counts. The zone is always UTC.
    unit: str
    checked: Literal["file", "docs", "none"]
    how: str
    looked: str
    traps: list[str]


class Between(BaseModel):
    """A number, or the lowest and highest it can be."""

    low: int
    high: int


class Amounts(BaseModel):
    """How much one download is, as far as that can be said."""

    package: str
    each: str
    # How many packages; None until the source was asked.
    files: int | None
    rows_each: int | None
    row: str
    opened: Between | None
    # How many times larger than the package, lowest and highest.
    grows: tuple[float, float] | None
    rows: Between | None
    columns: int
    memory: str
    # The notebook may not be able to open it.
    warn: bool = False


class Told(BaseModel):
    """What one kind of file is, with the numbers that can be told now."""

    about: Inside
    amounts: Amounts


class Asked(NamedTuple):
    source: str
    kind: str
    type: str
    category: str
    step: str
    base: str
    quote: str


@lru_cache(maxsize=1)
def _read() -> tuple[str, list[_File], dict[str, dict[str, object]]]:
    found = tomllib.loads(Path(__file__).with_name("inside.toml").read_text("utf-8"))
    return found["checked"], [_File.model_validate(f) for f in found["file"]], found["columns"]


def kind_of(data: str) -> str:
    """``bars-1m`` is bars, and ``mark-1m`` is a mark or index price."""
    family = data.partition("-")[0]
    return {"bars": "bars", "mark": "mark-index", "index": "mark-index"}.get(family, data)


def asked(target: DataTarget | SourceTarget, data: str) -> Asked:
    step = _ENDS.search(data)
    return Asked(
        target.source,
        kind_of(data),
        target.type,
        target.category if isinstance(target, DataTarget) else "",
        step[1] if step else "",
        target.base or "",
        target.quote or "",
    )


def _file(one: Asked) -> _File | None:
    for file in _read()[1]:
        if (
            file.source == one.source
            and one.kind in file.kinds
            and (not file.types or not one.type or one.type in file.types)
            and (not file.only or one.category in file.only)
            and one.category not in file.excluded
        ):
            return file
    return None


def _units(one: Asked) -> dict[str, str]:
    base, quote = one.base or "the coin", one.quote or "money"
    futures = one.type not in ("spot", "stock", "")
    counted = (one.source == "okx" and futures) or one.category == "inverse"
    return {
        "{base}": base,
        "{quote}": quote,
        "{size}": "contracts" if counted else base,
        # OKX's vol_ccy, the price of its options, and Bybit's inverse books.
        "{other}": base if futures else quote,
        "{price}": base if one.type == "option" else quote,
        "{base_or_usd}": "USD" if one.category == "inverse" else base,
    }


def _said(text: str, units: dict[str, str]) -> str:
    for name, word in units.items():
        text = text.replace(name, word)
    return text


def _place(name: str, main: list[str]) -> int:
    return main.index(name) + 1 if name in main else 0


def _columns(name: str, units: dict[str, str]) -> list[Column]:
    table = _read()[2][name]
    main = cast("list[str]", table["main"])
    found = [
        Column(
            name=column,
            means=_said(value[0], units),
            unit=_said(value[1], units),
            example=value[2],
            main=_place(column, main),
        )
        for column, value in cast("dict[str, list[str]]", table).items()
        if column not in ("main", "unclear", "also")
    ]
    found += [
        Column(name=column, main=_place(column, main))
        for column in cast("list[str]", table.get("unclear", []))
    ]
    return sorted(found, key=lambda column: column.main or len(main) + 1)


def _rows(file: _File, one: Asked) -> int | None:
    if file.rows == "bars":
        return 86_400 // _STEPS[one.step] if one.step else None
    return file.rows


def describe(one: Asked) -> Inside | None:
    if is_off(one.source):
        return None
    file = _file(one)
    if not file:
        return None
    units = _units(one)
    return Inside(
        package=file.package,
        holds=file.holds,
        plain=file.plain,
        each=file.each,
        row=file.row,
        rows=_rows(file, one),
        columns=_columns(file.columns, units),
        unit=(file.spot_unit if one.type in ("spot", "") else "") or file.unit,
        checked=file.checked,
        how=file.how,
        looked=_read()[0],
        traps=[_said(trap, units) for trap in file.traps],
    )


def meanings(one: Asked | None) -> dict[str, Column]:
    """Every column by its name, also by the other names the same source uses for it."""
    if not one or not (file := _file(one)):
        return {}
    found = {column.name: column for column in _columns(file.columns, _units(one))}
    also = cast("dict[str, str]", _read()[2][file.columns].get("also", {}))
    return found | {name: found[real] for name, real in also.items()}


def step(one: Asked | None) -> int | None:
    """Seconds between two rows, for files where every one of them must be there."""
    if not one or not (file := _file(one)) or not file.gapless:
        return None
    return _STEPS.get(one.step)


def memory() -> int | None:
    """How much memory this computer has."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def large(size: float) -> str:
    return f"{size / 1e9:.0f} GB" if size >= 9.5e9 else f"{size / 1e9:.1f} GB"


_PIECES = {"day": "one day", "hour": "one hour", "month": "one month", "all": "everything"}


def fits(reads: Reads, total: float | None, piece: float | None, has: int | None) -> Fits:
    """One sentence about this computer's memory, true for the notebook that is made."""
    if reads == "stream":
        return Fits("The notebook reads it one row at a time, so it fits in any memory.")
    if reads == "part":
        return Fits("The notebook opens only your market of one day, not the whole file.")
    word = _PIECES[reads]
    if total is None or piece is None:
        return Fits(f"The notebook opens {word} at a time." if reads != "all" else "")
    if has and piece * _NEEDED > has * 0.8:
        return Fits(
            f"Opening {word} can need {large(piece * _NEEDED)} of memory, and this computer "
            f"has {large(has)}. The notebook may not open it.",
            True,
        )
    if has and total * _NEEDED > has * 0.8:
        return Fits(
            f"Bigger than your memory of {large(has)}, so the notebook opens {word} at a time."
        )
    if total <= _QUICK:
        return Fits("Small. It opens in a second or two.")
    return Fits(
        "It fits in your memory."
        + (f" The notebook opens {word} at a time." if reads != "all" else "")
    )


class Fits(NamedTuple):
    text: str
    warn: bool = False


def amounts(
    one: Asked,
    files: int | None = None,
    size: int | None = None,
    *,
    sets: int = 1,
    has: int | None = None,
) -> Amounts | None:
    """What ``files`` packages of together ``size`` bytes are when they are opened.

    ``sets`` is how many datasets they are for: the notebook opens a day of each.
    """
    file = _file(one)
    if not file:
        return None
    each = _rows(file, one)
    rows = opened = None
    if files and each:
        rows = Between(low=files * each, high=files * each)
        if file.row_bytes:
            low, high = file.row_bytes
            opened = Between(low=files * each * low, high=files * each * high)
    if files and size and opened is None and file.opened:
        low, high = file.opened
        opened = Between(low=round(size * low), high=round(size * high))
    if files and size and rows is None and file.packed_row:
        low, high = file.packed_row
        rows = Between(low=round(size / high), high=round(size / low))
    total = opened.high if opened else None
    piece = None
    if total is not None and files:
        # OKX and Bitget need two files for one UTC day, and an hour is one of 24.
        together = 24 if file.each == "hour" and file.reads == "day" else 1
        together = 2 if one.source in ("okx", "bitget") and file.reads == "day" else together
        piece = total if file.reads == "all" else total / files * min(together * sets, files)
    said = fits(file.reads, total, piece, has if has is not None else memory())
    return Amounts(
        package=file.package,
        each=file.each,
        files=files,
        rows_each=each,
        row=file.row,
        opened=opened,
        grows=file.opened if file.package != "JSON" else None,
        rows=rows,
        columns=len(_columns(file.columns, {})),
        memory=said.text,
        warn=said.warn,
    )


def loads(one: Asked | None) -> Reads:
    """How much of these files the notebook holds at once."""
    file = _file(one) if one else None
    return file.reads if file else "all"
