"""What the user confirms on the Add data page. Nothing here is guessed."""

from __future__ import annotations

import re
from typing import Any, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from forge.catalog.models import ASSET, Exchange
from forge.historical.imports.models import ImportIdentity
from forge.shared.config.models import SettingsModel

# Symbols become identity keys and path components.
SYMBOL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._!-]{0,63}")


def symbol_for(file_symbol: str) -> str:
    """A catalogue symbol suggestion for a symbol as the file writes it."""
    cleaned = re.sub(r"[^A-Za-z0-9._!-]+", "_", file_symbol.strip()).strip("_.-!")
    return cleaned[:64]


class Source(SettingsModel, frozen=True):
    provider: str = Field(min_length=1, max_length=80, pattern=r"^\S(?:[^\r\n]*\S)?$")
    product: str = Field(min_length=1, max_length=120, pattern=r"^\S(?:[^\r\n]*\S)?$")
    origin: str = Field(min_length=1, max_length=500, pattern=r"^\S(?:[^\r\n]*\S)?$")


class Instrument(SettingsModel, frozen=True):
    instrument_type: Literal["spot", "perpetual", "future", "equity", "option"]
    market_category: Literal["spot", "linear", "inverse", "equity", "option"]
    symbol: str = Field(min_length=1)
    base_asset: str | None = Field(default=None, pattern=ASSET)
    quote_asset: str | None = Field(default=None, pattern=ASSET)
    settlement_asset: str | None = Field(default=None, pattern=ASSET)


class Rules(SettingsModel, frozen=True):
    quantity_type: Literal["base", "quote", "contracts"]
    tick_size: str
    qty_step: str | None = None
    contract_value: str | None = None
    contract_value_asset: str | None = None
    valid_from: AwareDatetime
    valid_to: AwareDatetime
    # Where the user checked these values.
    provenance: str = Field(min_length=1, pattern=r"\S")


class Market(SettingsModel, frozen=True):
    # The symbol as written in the file; empty when the file is one instrument.
    file_symbol: str = ""
    instrument: Instrument
    # Absent when the catalogue already has rules for these dates.
    rules: Rules | None = None


class AddRequest(SettingsModel, frozen=True):
    file: str = Field(min_length=1)
    answers: dict[str, Any]
    source: Source
    exchange: Exchange
    markets: list[Market] = Field(min_length=1, max_length=200)
    # The layout signature from inspection, so these answers are offered again.
    signature: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.answers.get("data") not in ("trades", "depth"):
            raise ValueError("Choose trades or L2 depth.")
        for market in self.markets:
            if not SYMBOL.fullmatch(market.instrument.symbol):
                raise ValueError(
                    f"The symbol {market.instrument.symbol!r} may use letters, digits and . _ ! -"
                )
            ImportIdentity(
                exchange=self.exchange.code,
                instrument_type=market.instrument.instrument_type,
                market_category=market.instrument.market_category,
                symbol=market.instrument.symbol,
            )
        for names in (
            [m.file_symbol for m in self.markets],
            [
                (m.instrument.instrument_type, m.instrument.market_category, m.instrument.symbol)
                for m in self.markets
            ],
        ):
            if len(set(names)) != len(names):
                raise ValueError("Each symbol in the file needs its own instrument.")
        return self
