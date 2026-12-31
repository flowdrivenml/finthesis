"""The Standard format tab of Get data: what is ready, what comes, and the columns.

"Ready" is only what a program says it converts and has checked with a real file.
Nothing here asks the internet.
"""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from forge.datastore.formats import formats
from forge.getdata import alpaca, catalogue
from forge.getdata.catalogue import KindSource
from forge.getdata.standard import Converts, Standard, State
from forge.getdata.targets import ALL_NAMES
from forge.shared.switched_off import is_off
from forge.studio.my_inside import standard as meanings

SOURCES = ("binance", "bybit", "okx", "alpaca", "databento")

# ready: a program converts it, checked with a real file. unchecked: without that check.
# program: ready as soon as finthesis-adapters is here. none: the source has no such data.
type CellState = Literal["ready", "unchecked", "program", "next", "planned", "none"]


class PlanRow(BaseModel):
    id: str
    name: str
    about: str
    data: list[str]
    next: list[str] = Field(default_factory=list[str])
    planned: list[str] = Field(default_factory=list[str])


class Example(BaseModel):
    """One invented trade."""

    source: str
    source_name: str = ""
    original: list[tuple[str, str]]
    standard: list[tuple[str, str]]


class StandardPlan(BaseModel):
    rows: list[PlanRow] = Field(validation_alias="row")
    examples: list[Example] = Field(validation_alias="example")


class StandardSource(BaseModel):
    id: str
    name: str


class StandardCell(BaseModel):
    source: str
    state: CellState
    # Whether the source says these times. None until its converter is built.
    event_time: bool | None = None
    receive_time: bool | None = None
    # The day it was checked with a real file.
    checked: str = ""
    # Where this data is got.
    path: str = ""


class StandardRow(BaseModel):
    id: str
    name: str
    about: str
    cells: list[StandardCell]


class FormatColumn(BaseModel):
    name: str
    means: str
    type: str
    optional: bool
    values: list[str]


class FormatShown(BaseModel):
    id: str
    name: str
    # It can still change.
    draft: bool
    columns: list[FormatColumn]


class StandardTable(BaseModel):
    sources: list[StandardSource]
    rows: list[StandardRow]
    program: State
    examples: list[Example]
    formats: list[FormatShown]


_FORMATS = {
    "trades": "Trades",
    "depth": "Order book",
    "quotes": "Best price",
    "bars": "Bars",
    "funding": "Funding",
    "open_interest": "Open interest",
    "prices": "Mark and index price",
    "liquidations": "Liquidations",
    "orders": "Single orders",
    "option_chain": "Option chains",
}
_TYPES = {
    "text": "text",
    "time": "time, UTC",
    "decimal": "exact number",
    "int": "whole number",
    "bool": "yes or no",
}


@lru_cache(maxsize=1)
def plan() -> StandardPlan:
    text = Path(catalogue.__file__).with_name("standard.toml").read_text("utf-8")
    return StandardPlan.model_validate(tomllib.loads(text))


def offered(row: str, source: str) -> KindSource | None:
    """The source's own data of this kind, as Get data has it."""
    kind = next((kind for kind in catalogue.load().kinds if kind.id == row), None)
    return next((one for one in kind.sources if one.id == source), None) if kind else None


def says(row: PlanRow, source: str, converts: list[Converts]) -> Converts | None:
    """What a program says about a box. A row can need more than one kind of data."""
    found = [one for one in converts if one.source == source and one.data in row.data]
    return min(found, key=lambda one: one.confirmed, default=None)


def _path(row: str, source: KindSource) -> str:
    if source.page:
        return f"/data-sources/{source.id}?" + urlencode({"data": row})
    if source.adapter:
        return f"/data-sources/{source.id}/{source.adapter}"
    return "/get-data?" + urlencode({"kind": row, "at": source.id})


def _cell(row: PlanRow, source: str, maker: Standard, converts: list[Converts]) -> StandardCell:
    data = offered(row.id, source)
    if data is None:
        return StandardCell(source=source, state="none")
    cell = StandardCell(source=source, state="none", path=_path(row.id, data))
    if found := says(row, source, converts):
        cell.state = "ready" if found.confirmed else "unchecked"
        cell.checked = found.confirmed
        cell.event_time, cell.receive_time = found.event_time, found.receive_time
    elif any(maker.needed(source, name) for name in row.data):
        cell.state = "program"
    elif source in row.next:
        cell.state = "next"
    elif source in row.planned:
        cell.state = "planned"
    return cell


def shown() -> list[FormatShown]:
    """Every format, from ``formats.toml``, with the columns in plain words."""
    words = meanings()
    return [
        FormatShown(
            id=name,
            name=_FORMATS.get(name, name),
            draft=spec.draft,
            columns=[
                FormatColumn(
                    name=column,
                    means=words[column].means if column in words else "",
                    type=_TYPES[kind.removesuffix("?")],
                    optional=kind.endswith("?"),
                    values=list(spec.values.get(column, [])),
                )
                for column, kind in spec.columns.items()
            ],
        )
        for name, spec in formats().items()
    ]


def table(maker: Standard) -> StandardTable:
    program = maker.says()
    converts = [*program.converts, *alpaca.CONVERTS]
    sources = [source for source in SOURCES if not is_off(source)]
    return StandardTable(
        sources=[StandardSource(id=source, name=ALL_NAMES[source]) for source in sources],
        rows=[
            StandardRow(
                id=row.id,
                name=row.name,
                about=row.about,
                cells=[_cell(row, source, maker, converts) for source in sources],
            )
            for row in plan().rows
        ],
        program=program.state,
        examples=[
            one.model_copy(update={"source_name": ALL_NAMES[one.source]})
            for one in plan().examples
            if not is_off(one.source)
        ],
        formats=shown(),
    )
