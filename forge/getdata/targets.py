"""What one instrument is called at one source. A symbol always comes from the
Instruments list or from the person; it is never guessed."""

from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from forge.historical.archives.config import ArchiveRequest, ArchiveScope

type GetType = Literal["spot", "perpetual", "future", "option", "stock"]
type GetCategory = Literal["spot", "linear", "inverse", "option", "stock"]

NAMES = {
    "binance": "Binance",
    "bybit": "Bybit",
    "okx": "OKX",
    "bitget": "Bitget",
    "gateio": "Gate.io",
    "alpaca": "Alpaca",
}
# Sources with their own page and their own list of markets, not the Instruments list.
MORE_NAMES = {
    "databento": "Databento",
    "deribit": "Deribit",
    "cryptohftdata": "CryptoHFTData",
    "lighter": "Lighter",
    "kraken": "Kraken",
    "hyperliquid": "Hyperliquid",
    "massive": "Massive",
    "kalshi": "Kalshi",
}
ALL_NAMES = {**NAMES, **MORE_NAMES}
type MoreId = Literal[
    "cryptohftdata", "lighter", "kraken", "hyperliquid", "massive", "kalshi", "databento", "deribit"
]
_SYMBOL = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"
_INVERSE_SECTIONS = ("coinm", "inverse", "COIN-FUTURES", "futures_btc")


class DataTarget(BaseModel):
    """One instrument as one source's archive knows it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Literal["binance", "bybit", "okx", "bitget", "gateio", "alpaca"]
    type: GetType
    category: GetCategory
    # The exchange's own symbol, as the list or the person wrote it.
    symbol: str = Field(pattern=_SYMBOL)
    base: str | None = None
    quote: str | None = None
    settle: str | None = None
    price_step: str | None = None
    size_step: str | None = None
    contract_size: str | None = None

    @property
    def scope(self) -> ArchiveScope:
        """What the archive is asked for: an instrument, a family or a coin."""
        parts = self.symbol.split("-")
        if self.source == "okx" and self.type != "spot":
            return ArchiveScope(kind="family", identifier="-".join(parts[:2]))
        if self.source == "bybit" and self.type == "option":
            return ArchiveScope(kind="base_coin", identifier=self.base or parts[0])
        symbol = self.symbol
        if self.source == "bitget":
            symbol = symbol.removesuffix("_CM")
        return ArchiveScope(kind="instrument", identifier=symbol)

    def request(self, data_type: Literal["trades", "order_book_l2"] = "trades") -> ArchiveRequest:
        if self.source == "alpaca" or self.type == "stock" or self.category == "stock":
            raise ValueError("The archives hold crypto only.")
        return ArchiveRequest(
            exchange=self.source,
            data_type=data_type,
            scope=self.scope,
            instrument_type=self.type,
            market_category=self.category,
        )

    @property
    def family(self) -> str | None:
        """Why the files hold more than the chosen instrument, if they do."""
        if self.source == "okx" and self.type in ("future", "option"):
            return (
                f"OKX gives one file for the whole {self.scope.identifier} family, "
                "so it holds other instruments too."
            )
        if self.source == "bybit" and self.type == "option":
            return f"Bybit gives options per coin, so this is every {self.scope.identifier} option."
        return None

    def dataset(self, kind: str) -> str:
        """``bybit/linear/btcusdt/trades``: one for each source, market and kind."""
        market = self.category
        if self.type == "future" and self.source == "okx":
            market += "-futures"
        symbol = re.sub(r"[^a-z0-9.-]", "-", self.scope.identifier.lower())
        return f"{self.source}/{market}/{symbol}/{kind}"

    def market(self) -> dict[str, object]:
        """The details copied into the dataset when it is made."""
        document: dict[str, object] = {
            "id": f"{self.source}:{self.category}:{self.symbol}",
            "symbol": self.symbol,
            "instrument": self.type,
        }
        for key, value in (
            ("base", self.base),
            ("quote", self.quote),
            ("settle", self.settle),
            ("tick_size", self.price_step),
            ("size_step", self.size_step),
            ("contract_size", self.contract_size),
        ):
            if value is not None:
                document[key] = value
        return document


class SourceTarget(BaseModel):
    """One market as a source's own list names it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: MoreId
    # The exchange inside the source, when it has several.
    venue: str = Field(default="", pattern=r"^[a-z0-9_]{0,40}$")
    # "event": one contract of a question, such as Kalshi's.
    type: GetType | Literal["event"]
    # Exactly as the source's list writes it. It only ever reaches an address encoded.
    symbol: str = Field(pattern=r"^[^\x00-\x20\\]{1,60}$")
    base: str | None = None
    quote: str | None = None
    # The source's own number for the market, and its smallest steps, when its list says.
    number: int | None = None
    price_step: str | None = None
    size_step: str | None = None

    @property
    def family(self) -> None:
        return None

    def dataset(self, kind: str) -> str:
        """``cryptohftdata/binance-futures/btcusdt/liquidations``."""
        parts = [self.source]
        if self.venue:
            parts.append(self.venue.replace("_", "-"))
        slug = re.sub(r"[^a-z0-9.-]+", "-", self.symbol.lower()).strip("-.")
        slug = re.sub(r"\.{2,}", ".", slug)
        # Two symbols must never share a folder: say which one when the slug lost something.
        if self.symbol != slug.upper():
            slug = f"{slug or 'market'}-{hashlib.sha256(self.symbol.encode()).hexdigest()[:6]}"
        return "/".join([*parts, slug, kind])

    def market(self) -> dict[str, object]:
        document: dict[str, object] = {
            "id": ":".join(p for p in (self.source, self.venue, self.symbol) if p),
            "symbol": self.symbol,
            "instrument": self.type,
        }
        for key, value in (
            ("base", self.base),
            ("quote", self.quote),
            ("tick_size", self.price_step),
            ("size_step", self.size_step),
            ("source_number", self.number),
        ):
            if value is not None:
                document[key] = value
        return document


def category(type: str, section: str) -> GetCategory:
    """From the section of the Instruments list the instrument is in."""
    if type == "spot":
        return "spot"
    if type == "option":
        return "option"
    return "inverse" if section in _INVERSE_SECTIONS else "linear"
