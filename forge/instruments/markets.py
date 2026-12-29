"""Browsing the stock, ETF, index and forex lists. Nothing here contacts anyone.

Crypto has its own reader in ``browse``; these lists are far larger and have no
exchange records to take apart, so everything here is one table and Polars.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from forge.instruments import alpaca, finance_database, places, store
from forge.instruments.model import SCHEMA

NOT_KNOWN = "Not known"
# Shown first on the Indices tab, in this order.
WELL_KNOWN = (
    "^GSPC",  # S&P 500
    "^NDX",  # NASDAQ-100
    "^GDAXI",  # DAX
    "^FTSE",  # FTSE 100
    "^DJI",
    "^IXIC",
    "^STOXX50E",
    "^FCHI",
    "^N225",
    "^HSI",
    "^RUT",
    "^VIX",
)
SIZES = ("Mega Cap", "Large Cap", "Mid Cap", "Small Cap", "Micro Cap", "Nano Cap")
# Filters and columns of each tab, in their first order.
FILTERS: dict[str, tuple[str, ...]] = {
    "stocks": ("country", "listed_in_country", "sector", "currency"),
    "etfs": ("category", "listed_in_country", "family", "currency"),
    "indices": ("category", "currency"),
    "forex": ("base", "quote"),
}
# Every detail that can be a column or a filter in a tab.
COLUMNS: dict[str, tuple[str, ...]] = {
    "stocks": (
        "country", "listed_in_country", "sector", "currency", "industry", "company_size",
        "exchange_name", "mic", "isin", "figi", "symbol", "status",
    ),
    "etfs": (
        "category", "listed_in_country", "family", "currency", "subcategory",
        "exchange_name", "mic", "isin", "symbol", "status",
    ),
    "indices": (
        "category", "currency", "subcategory", "listed_in_country", "exchange_name", "mic",
        "symbol", "status",
    ),
    "forex": ("base", "quote", "symbol", "status"),
}  # fmt: skip
# Details kept only in the record.
_IN_RECORD = {"company_size": "market_cap", "family": "family", "subcategory": "category"}
_KEPT = (
    "symbol", "name", "status", "country", "listed_in_country", "mic", "exchange_name",
    "currency", "sector", "industry", "category", "isin", "figi", "company_key", "base", "quote",
)  # fmt: skip


@dataclass(frozen=True)
class Wanted:
    market: str
    search: str = ""
    # A detail and the values of which any one will do.
    any_of: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    # A detail, "is" or "contains", and text: from "Add a filter".
    filters: tuple[tuple[str, str, str], ...] = ()
    delisted: bool = False
    # Only US listings with one of these symbols, as Alpaca writes them.
    at_alpaca: frozenset[str] | None = None
    # Only these symbols, each on its own and also when delisted.
    only: frozenset[str] | None = None
    sort: str = ""
    descending: bool = False


_FUND = re.compile(r"\b(ETF|ETN)\b")


def _only_at_alpaca(data_root: Path, market: str) -> list[dict[str, str | None]]:
    """What Alpaca has and neither saved list names, matched by exact symbol only.

    Alpaca does not say which are funds, so the word ETF or ETN in its own name
    decides the tab. Without both lists nothing can be called missing.
    """
    theirs = alpaca.named(data_root)
    paths = [finance_database.path_of(data_root, one) for one in ("stocks", "etfs")]
    if market not in ("stocks", "etfs") or not theirs or not all(p.exists() for p in paths):
        return []
    known = {
        alpaca.symbol_of(str(symbol)) for path in paths for symbol in store.load(path)["symbol"]
    }
    return [
        {
            **dict.fromkeys((*_KEPT, *_IN_RECORD)),
            "symbol": symbol,
            "name": name or symbol,
            "status": "trading",
            "listed_in_country": "United States",
            "exchange_name": exchange or None,
            "currency": "USD",
            "everything": "{}",
            "added_by": "Alpaca",
        }
        for symbol, (name, exchange) in theirs.items()
        if symbol not in known and bool(_FUND.search(name)) == (market == "etfs")
    ]


def _rank(rows: pl.DataFrame) -> pl.DataFrame:
    """Which listing speaks for its company: in the company's own country first,
    then in the US but not over the counter, then anywhere."""
    home = (pl.col("listed_in_country") == pl.col("country")).fill_null(False)
    american = (
        (pl.col("listed_in_country") == "United States")
        & (pl.col("mic") != places.OVER_THE_COUNTER)
    ).fill_null(False)
    tier = pl.when(home).then(0).when(american).then(1).otherwise(2)
    order = {mic: index for index, mic in enumerate(places.HOME)}
    # Elsewhere, national exchanges come before Germany's regional ones and OTC.
    last = {m: 900 for m, c in places.COUNTRY.items() if c == "Germany"}
    last |= {places.OVER_THE_COUNTER: 990, **order}
    within = pl.col("mic").replace_strict(last, default=500, return_dtype=pl.Int32).fill_null(999)
    return (
        rows.with_columns(tier=tier, within=within, length=pl.col("symbol").str.len_chars())
        .sort("tier", "within", "length", "symbol")
        .with_row_index("rank")
        .drop("tier", "within", "length")
    )


class Snapshot:
    """One market's list at one moment."""

    def __init__(self, data_root: Path, market: str) -> None:
        self.market = market
        path = finance_database.path_of(data_root, market)
        self.meta = store.read_meta(path)
        table = store.load(path) if path.exists() else pl.DataFrame(schema=SCHEMA)
        table = table.filter(pl.col("valid_to").is_null())
        record = pl.col("everything")
        rows = table.select(
            *_KEPT,
            "everything",
            *(record.str.json_path_match(f"$.{old}").alias(new) for new, old in _IN_RECORD.items()),
        )
        rows = rows.with_columns(added_by=pl.lit(None, dtype=pl.String))
        if extra := _only_at_alpaca(data_root, market):
            found = pl.DataFrame(extra, schema={name: pl.String for name in extra[0]})
            rows = pl.concat([rows, found.select(rows.columns)], how="vertical_relaxed")
        rows = rows.with_columns(
            haystack=pl.concat_str(
                "name", "symbol", "isin", separator="\n", ignore_nulls=True
            ).str.to_lowercase(),
            group=pl.coalesce("company_key", pl.concat_str(pl.lit("symbol:"), "symbol")),
        )
        self.rows = _rank(rows)
        self.listings = self.rows.group_by("group").len("listings")

    def _values(self, key: str) -> pl.Expr:
        if key not in COLUMNS[self.market]:
            raise ValueError(f"Unknown detail for {self.market}: {key}")
        return pl.col(key)

    def _conditions(self, wanted: Wanted) -> dict[str, pl.Expr]:
        """One condition for each thing chosen, by the detail it is about."""
        found: dict[str, pl.Expr] = {}
        if wanted.only is not None:
            found[" only"] = pl.col("symbol").is_in(sorted(wanted.only))
        elif not wanted.delisted:
            found[" delisted"] = pl.col("status") != "delisted"
        if wanted.at_alpaca is not None:
            symbol = pl.col("symbol").str.replace_all("-", ".", literal=True)
            found[" alpaca"] = (pl.col("listed_in_country") == "United States").fill_null(
                False
            ) & symbol.is_in(sorted(wanted.at_alpaca))
        for number, word in enumerate(wanted.search.lower().split()):
            found[f" search {number}"] = pl.col("haystack").str.contains(word, literal=True)
        for key, values in wanted.any_of.items():
            column = self._values(key)
            condition = column.is_in([v for v in values if v != NOT_KNOWN]).fill_null(False)
            if NOT_KNOWN in values:
                condition |= column.is_null()
            found[key] = condition
        for number, (key, op, text) in enumerate(wanted.filters):
            column = self._values(key).str.to_lowercase()
            if op == "contains":
                condition = column.str.contains(text.lower(), literal=True)
            else:
                condition = column == text.lower()
            found[f" filter {number}"] = condition.fill_null(False)
        return found

    def _matching(self, wanted: Wanted, without: str = "") -> pl.DataFrame:
        conditions = [c for key, c in self._conditions(wanted).items() if key != without]
        return self.rows.filter(*conditions) if conditions else self.rows

    def count(self, wanted: Wanted) -> int:
        """How many rows the tab would show: companies, or instruments."""
        return self._matching(wanted)["group"].n_unique()

    def select(self, wanted: Wanted) -> pl.DataFrame:
        """One row for each company: the best listing among those that match."""
        # A company is one row, but someone's own list has what they chose in it.
        one = "group" if wanted.only is None else "symbol"
        found = self._matching(wanted).sort("rank").unique(one, keep="first")
        found = found.join(self.listings, on="group", how="left")
        name = pl.col("name").str.to_lowercase()
        key = wanted.sort
        if key and key != "name":
            column = self._values(key)
            if key == "company_size":
                order = {size: index for index, size in enumerate(SIZES)}
                column = column.replace_strict(order, default=None, return_dtype=pl.Int32)
            else:
                column = column.str.to_lowercase()
            return found.sort(
                [column, name, pl.col("rank")],
                descending=[wanted.descending, False, False],
                nulls_last=True,
            )
        if key == "name":
            return found.sort([name, pl.col("rank")], descending=[wanted.descending, False])
        if self.market == "stocks":
            # The biggest companies first, so the list opens on names people know.
            order = {size: index for index, size in enumerate(SIZES)}
            size = pl.col("company_size").replace_strict(order, default=9, return_dtype=pl.Int32)
            return found.sort(size.fill_null(9), -pl.col("listings").cast(pl.Int64), name)
        if self.market == "forex":
            # Currencies people know first, the most traded before the rest.
            def place(column: str) -> pl.Expr:
                major = {code: index for index, code in enumerate(places.MAJOR)}
                known = pl.when(pl.col(column).is_in(sorted(places.KNOWN))).then(50).otherwise(1000)
                return (
                    pl.col(column)
                    .replace_strict(major, default=known, return_dtype=pl.Int32)
                    .fill_null(1000)
                )

            itself = (pl.col("base") == pl.col("quote")).fill_null(False)
            return found.sort(itself, place("base") + place("quote"), place("base"), name)
        if self.market == "indices":
            # The indices people know first; most names begin with digits.
            order = {symbol: index for index, symbol in enumerate(WELL_KNOWN)}
            known = pl.col("symbol").replace_strict(
                order, default=len(order), return_dtype=pl.Int32
            )
            return found.sort(known, name, pl.col("rank"))
        return found.sort(name, pl.col("rank"))

    def facet(self, wanted: Wanted, key: str) -> list[tuple[str, int]]:
        """Each value of a detail with how many rows it would give, most used first.

        Counted with every other choice applied, so several values can be ticked.
        """
        counted = (
            self._matching(wanted, without=key)
            .group_by(self._values(key).fill_null(NOT_KNOWN).alias("value"))
            .agg(count=pl.col("group").n_unique())
            .sort("count", "value", descending=[True, False])
        )
        return [(str(value), int(count)) for value, count in counted.iter_rows()]

    def row(self, symbol: str) -> dict[str, object] | None:
        found = self.rows.filter(pl.col("symbol") == symbol)
        return found.row(0, named=True) if found.height else None

    def listings_of(self, symbol: str) -> pl.DataFrame:
        """Every listing of the company that has this symbol, the main one first."""
        group = self.rows.filter(pl.col("symbol") == symbol)["group"]
        if not group.len():
            return self.rows.clear()
        return self.rows.filter(pl.col("group") == group[0]).sort(
            pl.col("status") == "delisted", "rank"
        )


class Saved:
    """A market's snapshot, read again only when its file changes."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self._cached: dict[str, tuple[tuple[float, ...], Snapshot]] = {}

    def snapshot(self, market: str) -> Snapshot:
        if market not in FILTERS:
            raise ValueError(f"Unknown market: {market}")
        path = finance_database.path_of(self.data_root, market)
        # Alpaca's extra symbols depend on its list and on both of ours.
        behind = [path, alpaca.assets_file(self.data_root)]
        behind += [finance_database.path_of(self.data_root, one) for one in ("stocks", "etfs")]
        changed = tuple(one.stat().st_mtime if one.exists() else 0.0 for one in behind)
        cached = self._cached.get(market)
        if cached is None or cached[0] != changed:
            cached = self._cached[market] = (changed, Snapshot(self.data_root, market))
        return cached[1]
