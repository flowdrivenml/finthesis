"""Databento in the list of sources with their own page.

Its markets, price and purchase are on that page, in ``forge.getdata.databento``.
Nothing here asks Databento, so no download queue can ever spend money.
"""

from __future__ import annotations

from datetime import date
from typing import NoReturn

from forge.shared.errors import FinThesisError

from ..databento import TERMS
from ..targets import SourceTarget
from .base import Context, SourceChoice, SourceInfo, SourceMarket, SourcePlan

INFO = SourceInfo(
    id="databento",
    name="Databento",
    about="US futures, stocks and options with your own account.",
    terms=TERMS,
    terms_url="https://databento.com/pricing",
    docs_url="https://databento.com/docs",
    data=[
        SourceChoice(id="bars-1d", kind="bars", name="Daily bars"),
        SourceChoice(id="trades", kind="trades", name="Every trade"),
        SourceChoice(id="quotes", kind="quotes", name="Best price"),
        SourceChoice(id="levels", kind="order-book", name="10 price levels"),
        SourceChoice(id="orders", kind="order-book", name="Every order"),
        SourceChoice(id="option-trades", kind="option-trades", name="Option trades"),
    ],
    cost="Databento bills your account for what you buy. You see the price first.",
    cost_url="https://databento.com/pricing",
)


def _page() -> NoReturn:
    raise FinThesisError("Databento data is chosen and bought on the Databento page.")


async def markets(ctx: Context, exchange: str, data: str) -> list[SourceMarket]:
    _page()


async def plan(
    ctx: Context, targets: list[SourceTarget], data: str, first: date, last: date
) -> SourcePlan:
    _page()


async def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> None:
    _page()
