"""Sources with their own page: their own list of markets and their own files.

Nothing here runs or connects until the person presses a button.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from ..targets import SourceTarget
from . import cryptohftdata, databento, deribit, hyperliquid, kalshi, kraken, lighter, massive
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


SOURCES: dict[str, Source] = {
    "cryptohftdata": cryptohftdata,
    "lighter": lighter,
    "kraken": kraken,
    "hyperliquid": hyperliquid,
    "massive": massive,
    "kalshi": kalshi,
    "databento": databento,
    "deribit": deribit,
}


def costs(source: str) -> bool:
    """Whether every download from this source is charged to the person."""
    return source in SOURCES and bool(SOURCES[source].INFO.cost)
