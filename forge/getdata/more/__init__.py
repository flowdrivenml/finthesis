"""Sources with their own page: their own list of markets and their own files.

Nothing here runs or connects until the person presses a button.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from ..targets import SourceTarget
from . import cryptohftdata, kraken, lighter
from .base import Context, SourceInfo, SourceMarket, SourcePlan


class Source(Protocol):
    INFO: SourceInfo

    async def markets(self, ctx: Context, exchange: str, data: str) -> list[SourceMarket]: ...

    async def plan(
        self, ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
    ) -> SourcePlan: ...

    async def run(
        self, ctx: Context, target: SourceTarget, data: str, first: date, last: date
    ) -> None: ...


SOURCES: dict[str, Source] = {"cryptohftdata": cryptohftdata, "lighter": lighter, "kraken": kraken}
