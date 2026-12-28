"""Questions a person can start from, and the small notebook that each one becomes.

The questions are in ``questions.toml``. The notebook reads the original files in the
same way as every other notebook from Get data, and is written like those of Study.
"""

from __future__ import annotations

import json
import tomllib
from collections.abc import Sequence
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from forge.lab import editors
from forge.shared.errors import FinThesisError
from forge.study import notebooks

from . import notebook
from .notebook import Source
from .targets import NAMES, DataTarget

type Need = Literal["bars", "funding"]

# Bars of an hour are enough and small. Finer ones are used when they are here already.
STEPS = ("1h", "15m", "5m", "1m")

# What each source calls the time, and what the questions look at.
_BARS = {
    "binance": ("open_time", {"close": "close", "traded": "quote_volume"}),
    "okx": ("open_time", {"close": "close", "traded": "vol_quote"}),
    "alpaca": ("t", {"close": "c", "traded": "v"}),
}
_FUNDING = {
    "binance": ("calc_time", {"rate": "last_funding_rate"}),
    "okx": ("funding_time", {"rate": "funding_rate"}),
}

_SHARED = '''import matplotlib.pyplot as plt
import numpy as np


def chance(found, by_luck):
    """How often luck did at least as well. Never quite 0: it was only tried so often."""
    by_luck = np.asarray(by_luck)
    return (1 + (by_luck >= found - 1e-12).sum()) / (1 + len(by_luck))'''


class Question(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z-]{1,30}$")
    ask: str
    about: str
    needs: list[Need]
    least: int
    why: str
    code: list[str]
    not_shown: str


@lru_cache(maxsize=1)
def every() -> list[Question]:
    found = tomllib.loads(Path(__file__).with_name("questions.toml").read_text("utf-8"))
    return [Question.model_validate(one) for one in found["question"]]


def find(identity: str) -> Question:
    for one in every():
        if one.id == identity:
            return one
    raise FinThesisError("There is no such question.")


def for_target(target: DataTarget) -> list[Question]:
    """The questions whose data this source has, and this notebook can read."""
    can = {"bars": target.source in _BARS, "funding": target.source in _FUNDING}
    if target.type != "perpetual":
        can["funding"] = False
    if target.type == "option":
        return []
    return [one for one in every() if all(can[need] for need in one.needs)]


def year(yesterday: date) -> tuple[date, date]:
    """The last twelve whole months that every source has published by now."""
    last = (yesterday - timedelta(days=5)).replace(day=1) - timedelta(days=1)
    return (last + timedelta(days=1)).replace(year=last.year - (last.month != 12)), last


def _ready(name: str, source: Source, call: str) -> str:
    where = _FUNDING if name == "funding" else _BARS
    time, columns = where[source.target.source]
    wanted = ", ".join(f"{name}={column!r}" for name, column in columns.items())
    first, last = source.first, source.last
    return "\n".join(
        [
            f"{name} = every_day(",
            f"    lambda day: {call},",
            f"    date({first.year}, {first.month}, {first.day}),",
            f"    date({last.year}, {last.month}, {last.day}),",
            f"    {time!r},",
            f"    {wanted},",
            ")",
        ]
    )


def content(identity: str, editor: editors.Editor, sources: Sequence[Source]) -> str:
    """The notebook of a question. ``sources`` are of one instrument."""
    question = find(identity)
    by_need: dict[str, Source] = {}
    for source in sources:
        by_need.setdefault(source.data.partition("-")[0], source)
    if missing := [need for need in question.needs if need not in by_need]:
        names = {"bars": "bars", "funding": "funding rates"}
        raise FinThesisError(
            f"This question needs {' and '.join(names[need] for need in missing)}, "
            "and there are none for these days."
        )
    used = [by_need[need] for need in question.needs]
    target = used[0].target
    assert isinstance(target, DataTarget)
    helpers, calls = notebook.reading(used)
    unit = "shares" if target.type == "stock" else target.quote or "money"
    # Binance counts contracts in dollars here, and gives what was traded in the coin.
    unit = target.base if target.category == "inverse" else unit
    zone = "America/New_York" if target.type == "stock" else "UTC"
    title = f"{target.symbol} {target.type}, {NAMES[target.source]}"
    first, last = used[0].first, used[0].last
    ready = "\n".join(
        [
            f"NAME = {json.dumps(title, ensure_ascii=False)}",
            f"ZONE = {zone!r}",
            f"UNIT = {unit!r}",
            f"LEAST = {question.least}  # days",
            *(
                _ready(need, source, call)
                for need, source, call in zip(question.needs, used, calls, strict=True)
            ),
            "print(f\"{bars.height:,} bars, {bars['time'][0]:%d %B %Y} to {bars['time'][-1]:%d %B %Y}\")",
        ]
    )
    cells = [
        ("md", f"# {question.ask}\n\n{title}, {first} to {last}.\n\n{question.why.strip()}"),
        *(("code", helper) for helper in helpers),
        ("code", _SHARED),
        ("code", ready),
        *(("code", cell.strip()) for cell in question.code),
        (
            "md",
            f"## What this does not show\n\n{question.not_shown.strip()}\n\nThis is not advice.",
        ),
    ]
    return notebooks.written(cells, editor)
