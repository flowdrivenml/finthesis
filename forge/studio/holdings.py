"""Which of the instruments on the Instruments page there is data of here.

Always by the source's exact name for the instrument, never by a similar one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import cast, get_args

import polars as pl
from pydantic import BaseModel

from forge.datastore import coverage
from forge.getdata.jobs import GetKind
from forge.getdata.targets import DataTarget, category
from forge.instruments import alpaca
from forge.studio import get_data
from forge.studio.my_rows import Pair, Reader, pairs

_KINDS = cast("tuple[str, ...]", get_args(GetKind.__value__))
# CryptoHFTData's name for the exchanges that the Instruments list has too.
_RECORDED = {
    ("binance", "linear"): "binance_futures",
    ("bybit", "linear"): "bybit",
    ("okx", "linear"): "okx_futures",
    ("bitget", "linear"): "bitget_futures",
    ("hyperliquid", "linear"): "hyperliquid_futures",
    ("binance", "spot"): "binance_spot",
    ("bybit", "spot"): "bybit_spot",
    ("okx", "spot"): "okx_spot",
    ("bitget", "spot"): "bitget_spot",
    ("kraken", "spot"): "kraken_spot",
    ("hyperliquid", "spot"): "hyperliquid_spot",
}
US = "United States"

# Exchange, section and symbol; for the other lists "stocks" or "etfs", "" and the symbol.
type Key = tuple[str, str, str]


class Holding(BaseModel):
    """One dataset of an instrument."""

    # Its row on My data.
    id: str
    kind: str
    # The size of a bar, such as ``1h``.
    step: str = ""
    source: str
    first: date | None = None
    last: date | None = None


def kind_id(data: str) -> str:
    """The kind of data in a dataset's last name: ``bars-1h`` is ``bars``."""
    family = data.partition("-")[0]
    if family in ("mark", "index"):
        return "mark-index"
    return "bars" if family == "bars" else data


def recorded(exchange: str, category: str) -> str:
    return _RECORDED.get((exchange, category), "")


@dataclass(frozen=True)
class Index:
    """The registry, looked up by a source's own name for an instrument."""

    folders: Mapping[str, list[Pair]]
    markets: Mapping[str, list[Pair]]

    @classmethod
    def of(cls, reader: Reader) -> Index:
        folders: dict[str, list[Pair]] = {}
        markets: dict[str, list[Pair]] = {}
        every, _ = reader.every()
        for pair in pairs(every):
            dataset = pair.main.dataset
            folders.setdefault(dataset.name.rpartition("/")[0], []).append(pair)
            for market in dataset.markets:
                markets.setdefault(market.id, []).append(pair)
        return cls(folders, markets)

    def held(self, known: Known) -> list[Pair]:
        found = list(self.folders.get(known.folder, ())) if known.folder else []
        found += [pair for name in known.names for pair in self.markets.get(name, ())]
        return list({pair.id: pair for pair in found}.values())


@dataclass(frozen=True)
class Known:
    """Everything one instrument is called in the registry."""

    folder: str
    names: tuple[str, ...]


def known_target(target: DataTarget) -> Known:
    names = [f"{target.source}:{target.category}:{target.symbol}"]
    if target.type == "stock":
        names.append(f"massive:{target.symbol}")
    if venue := recorded(target.source, target.category):
        names.append(f"cryptohftdata:{venue}:{target.symbol}")
    return Known(target.dataset("x").rpartition("/")[0], tuple(names))


def known_row(row: dict[str, object]) -> Known:
    """The same for a row of the crypto list, also when its exchange has no files."""
    if target := get_data.target_of_row(row):
        return known_target(target)
    exchange, symbol = str(row["exchange"]), str(row["symbol"])
    names: list[str] = []
    if venue := recorded(exchange, category(str(row["type"]), str(row["section"]))):
        names.append(f"cryptohftdata:{venue}:{symbol}")
    if exchange == "hyperliquid" and row["type"] == "perpetual":
        names.append(f"hyperliquid:perps:{symbol}")
    return Known("", tuple(names))


def holdings(index: Index, known: Known) -> list[Holding]:
    found: list[Holding] = []
    for pair in index.held(known):
        dataset = pair.main.dataset
        data = dataset.name.rpartition("/")[2]
        kind = kind_id(data)
        days = coverage.dates(pair.main.coverage.days)
        found.append(
            Holding(
                id=pair.id,
                kind=kind if kind in _KINDS else dataset.type,
                step=data.partition("-")[2] if kind in ("bars", "mark-index") else "",
                source=dataset.source,
                first=days[0][0] if days else None,
                last=days[-1][1] if days else None,
            )
        )
    return sorted(found, key=lambda held: (held.kind, held.step, held.id))


def _named(index: Index) -> set[str]:
    """Every symbol, and every start of one, that a dataset is about."""
    symbols = {identity.rpartition(":")[2] for identity in index.markets}
    return symbols | {"-".join(symbol.split("-")[:2]) for symbol in symbols}


def crypto_keys(index: Index, rows: pl.DataFrame) -> set[Key]:
    """The instruments of the crypto list that there is data of."""
    if not index.markets or not rows.height:
        return set()
    # OKX's files hold a whole family, so its first two parts are enough there.
    named = list(_named(index))
    family = pl.col("symbol").str.split("-").list.slice(0, 2).list.join("-")
    likely = rows.filter(pl.col("symbol").is_in(named) | family.is_in(named))
    found: set[Key] = set()
    for row in likely.iter_rows(named=True):
        if index.held(known_row(row)):
            found.add((str(row["exchange"]), str(row["section"]), str(row["symbol"])))
    return found


def share_keys(index: Index, market: str, rows: pl.DataFrame) -> set[Key]:
    """The US stocks or ETFs that there is data of."""
    named = {
        identity.removeprefix("alpaca:stock:")
        for identity in index.markets
        if identity.startswith("alpaca:stock:")
    } | {
        identity.removeprefix("massive:")
        for identity in index.markets
        if identity.startswith("massive:")
    }
    if not named or not rows.height:
        return set()
    listed: Iterable[str] = rows.filter(pl.col("listed_in_country") == US)["symbol"]
    return {(market, "", symbol) for symbol in listed if alpaca.symbol_of(symbol) in named}
