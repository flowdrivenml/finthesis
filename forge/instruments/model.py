"""The columns every exchange file has."""

from dataclasses import dataclass
from typing import Literal

import polars as pl

EXCHANGES = {
    "binance": "Binance",
    "bybit": "Bybit",
    "okx": "OKX",
    "bitget": "Bitget",
    "gateio": "Gate.io",
    "hyperliquid": "Hyperliquid",
    "deribit": "Deribit",
}
TYPES = ("spot", "perpetual", "future", "option", "other")
STATUSES = ("upcoming", "trading", "paused", "expired", "delisted")
GONE = frozenset(("expired", "delisted"))

Kind = Literal["text", "exact", "time"]

COLUMNS: dict[str, Kind] = {
    "exchange": "text",
    "section": "text",
    "symbol": "text",
    "type": "text",
    "base": "text",
    "quote": "text",
    "settle": "text",
    "coin": "text",
    "coin_multiplier": "exact",
    "status": "text",
    "listed": "time",
    "expires": "time",
    "delisted": "time",
    "strike": "exact",
    "option": "text",
    "price_step": "exact",
    "size_step": "exact",
    "smallest_order": "exact",
    "smallest_order_value": "exact",
    "contract_size": "exact",
    "contract_size_unit": "text",
    "max_leverage": "exact",
    "funding_hours": "exact",
    "maker_fee": "exact",
    "taker_fee": "exact",
    # "exchange", or "ccxt <version>". Files written before this column are the former.
    "source": "text",
    "everything": "text",
    "valid_from": "time",
    "valid_to": "time",
    "first_seen": "time",
    "last_seen": "time",
}
HISTORY = ("valid_from", "valid_to", "first_seen", "last_seen")
_DTYPES: dict[Kind, pl.DataType] = {
    "text": pl.String(),
    "exact": pl.Decimal(38, 18),
    "time": pl.Datetime("ns", "UTC"),
}
SCHEMA = pl.Schema({name: _DTYPES[kind] for name, kind in COLUMNS.items()})

# One instrument in one period. Times are nanoseconds since 1970.
type Row = dict[str, object]


@dataclass(frozen=True)
class Item:
    """One record as the exchange sent it, with what had to be looked up beside it."""

    raw: dict[str, object]
    beside: dict[str, object]
