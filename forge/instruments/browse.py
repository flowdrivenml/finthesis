"""Searching, filtering and paging the saved list for the Studio page.

The whole current list is held in memory and only one page of it is handed out.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import cast

import polars as pl

from forge.instruments import query, store, through_ccxt
from forge.instruments.model import COLUMNS, GONE, HISTORY
from forge.instruments.values import array, decimal, dump, obj, parse

# The common details by the names people read. Identity and history are not offered.
LABELS = {
    "type": "Type",
    "section": "Exchange’s section",
    "symbol": "Symbol",
    "base": "Base",
    "quote": "Quoted in",
    "settle": "Settled in",
    "coin": "Coin",
    "coin_multiplier": "Coins in one unit",
    "status": "Status",
    "listed": "Listed",
    "expires": "Expires",
    "delisted": "Delisting",
    "strike": "Strike",
    "option": "Call or put",
    "price_step": "Price step",
    "size_step": "Size step",
    "smallest_order": "Smallest order",
    "smallest_order_value": "Smallest order value",
    "contract_size": "Contract size",
    "contract_size_unit": "Contract size is in",
    "max_leverage": "Maximum leverage",
    "funding_hours": "Hours between funding",
    "maker_fee": "Maker fee",
    "taker_fee": "Taker fee",
}
_DAY = 86_400 * 10**9


def plain(value: object) -> str | None:
    """A value as text: exact numbers without padding, times in ISO form."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return "0" if value == 0 else f"{value.normalize():f}"
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _leaves(value: object, prefix: str, found: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key, item in obj(cast("object", value)).items():
            _leaves(item, f"{prefix}.{key}" if prefix else key, found)
        return
    if isinstance(value, list):
        listed = array(cast("object", value))
        labels = [obj(item).get("filterType") for item in listed]
        # Binance's filters are a list of labelled entries.
        if listed and all(isinstance(label, str) for label in labels):
            for label, item in zip(labels, listed, strict=True):
                rest = {k: v for k, v in obj(item).items() if k != "filterType"}
                _leaves(rest, f"{prefix}.{label}", found)
            return
    if value is None or value == "" or value == []:
        return
    found[prefix] = value if isinstance(value, str) else dump(cast("object", value))


def leaves(everything: str) -> dict[str, str]:
    """Every field of a record under its own dotted name, as text."""
    found: dict[str, str] = {}
    _leaves(parse(everything), "", found)
    return found


@dataclass
class Filter:
    """`key` is a common column, or `exchange:field` for an exchange's own."""

    key: str
    op: str
    value: str


@dataclass
class Wanted:
    search: str = ""
    exchange: str = ""
    type: str = ""
    coin: str = ""
    quote: str = ""
    settle: str = ""
    # "open" leaves out what is expired or delisted; "any" leaves out nothing.
    status: str = "open"
    filters: list[Filter] = field(default_factory=list[Filter])
    columns: list[str] = field(default_factory=list[str])
    sort: str = "name"
    descending: bool = False


class Snapshot:
    """The saved list at one moment."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        rows = query.table(data_root)
        spot = pl.col("type").is_in(["spot", "perpetual", "option"])
        pair = (
            pl.when(pl.col("quote").is_null())
            .then(pl.col("base"))
            .otherwise(pl.col("base") + "/" + pl.col("quote"))
        )
        dated = pair + pl.lit(" ") + pl.col("expires").dt.strftime("%-d %b %Y")
        self.rows = rows.with_columns(
            name=pl.when(spot | pl.col("expires").is_null()).then(pair).otherwise(dated)
        ).with_row_index("row")
        self.exchanges = store.shown(data_root)
        self._own: dict[str, list[dict[str, str]]] = {}

    @cached_property
    def history(self) -> pl.DataFrame:
        """Every version of every instrument on show."""
        return query.table(self.data_root, history=True)

    def own(self, exchange: str) -> list[dict[str, str]]:
        """Each row's own fields, read once. Other exchanges' rows are empty."""
        if exchange not in self._own:
            self._own[exchange] = [
                leaves(everything) if name == exchange else {}
                for name, everything in self.rows.select("exchange", "everything").iter_rows()
            ]
        return self._own[exchange]

    @cached_property
    def fields(self) -> list[tuple[str, str, str, str]]:
        """Every detail that can be filtered or shown: key, label, exchange, kind."""
        kinds = {"text": "text", "exact": "number", "time": "date"}
        found = [(key, label, "", kinds[COLUMNS[key]]) for key, label in LABELS.items()]
        for exchange in sorted(set(self.rows["exchange"])):
            numeric: dict[str, bool] = {}
            for record in self.own(exchange):
                for name, value in record.items():
                    numeric[name] = numeric.get(name, True) and decimal(value) is not None
            found += [
                (f"{exchange}:{name}", name, exchange, "number" if numeric[name] else "text")
                for name in sorted(numeric)
            ]
        return found

    def values(self, key: str) -> pl.Series:
        """One detail for every row: the common column, or an exchange's own field."""
        if key in LABELS:
            return self.rows[key]
        exchange, _, name = key.partition(":")
        if exchange not in self.exchanges or not name:
            raise ValueError(f"Unknown detail: {key}")
        return pl.Series(key, [r.get(name) for r in self.own(exchange)], pl.String)

    def kind(self, key: str) -> str:
        return next((kind for k, _, _, kind in self.fields if k == key), "text")

    def comparable(self, key: str) -> pl.Series:
        values = self.values(key)
        if key not in LABELS and self.kind(key) == "number":
            return values.cast(pl.Float64, strict=False)
        return values

    def _matches(self, wanted: Filter) -> pl.Series:
        """True, false, or empty when the instrument has no such detail."""
        kind = self.kind(wanted.key)
        values = self.comparable(wanted.key)
        if kind == "number":
            number = decimal(wanted.value)
            if number is None:
                raise ValueError(f"Not a number: {wanted.value}")
            target = float(number)
            values = values.cast(pl.Float64, strict=False)
            if wanted.op == "ge":
                return values >= target
            if wanted.op == "le":
                return values <= target
            return values == target
        if kind == "date":
            day = datetime.fromisoformat(wanted.value).replace(tzinfo=UTC)
            if wanted.op == "before":
                return values < day
            return values >= day + timedelta(days=1)
        text = values.cast(pl.String).str.to_lowercase()
        if wanted.op == "contains":
            return text.str.contains(wanted.value.lower(), literal=True)
        return text == wanted.value.lower()

    def select(self, wanted: Wanted) -> tuple[pl.DataFrame, int]:
        """The matching rows, and how many were left out for lacking a filtered detail."""
        keep = pl.Series([True] * self.rows.height, dtype=pl.Boolean)
        for name in ("exchange", "type", "coin", "quote", "settle"):
            if value := getattr(wanted, name):
                keep &= (self.rows[name] == value).fill_null(False)
        status = self.rows["status"]
        if wanted.status == "open":
            keep &= ~status.is_in(list(GONE)).fill_null(False)
        elif wanted.status != "any":
            keep &= (status == wanted.status).fill_null(False)
        for word in wanted.search.lower().split():
            found = pl.Series([False] * self.rows.height, dtype=pl.Boolean)
            for name in ("symbol", "base", "coin", "quote", "exchange", "name"):
                column = self.rows[name].str.to_lowercase()
                found |= column.str.contains(word, literal=True).fill_null(False)
            keep &= found
        lacking = pl.Series([False] * self.rows.height, dtype=pl.Boolean)
        passes = keep.clone()
        for chosen in wanted.filters:
            result = self._matches(chosen)
            lacking |= result.is_null()
            passes &= result.fill_null(False)
            # Left out only for lacking a detail when nothing else rules it out.
            keep &= result.fill_null(True)
        return self.rows.filter(passes), int((keep & lacking).sum())

    def listing(self, wanted: Wanted) -> tuple[pl.DataFrame, int, int]:
        """Instruments, with options drawn together by exchange and coin, sorted."""
        found, left_out = self.select(wanted)
        key = wanted.sort
        sorter = pl.col("name") if key == "name" else pl.col("sorter")
        if key != "name":
            every = self.rows[key] if key == "exchange" else self.comparable(key)
            found = found.with_columns(sorter=every.gather(found["row"]))
        else:
            found = found.with_columns(sorter=pl.col("name"))
        shown = ["row", "exchange", "coin", "name", "type", "sorter"]
        single = found.filter(pl.col("type") != "option").select(shown)
        groups = (
            found.filter(pl.col("type") == "option")
            .group_by("exchange", "coin")
            .agg(pl.len().alias("options"))
        )
        common = {"row": pl.UInt32, "type": pl.String, "sorter": single.schema["sorter"]}
        grouped = groups.with_columns(
            row=pl.lit(None, common["row"]),
            name=pl.col("coin") + " options",
            type=pl.lit("option"),
            sorter=pl.lit(None, common["sorter"]),
        )
        if key in ("exchange", "type"):
            grouped = grouped.with_columns(sorter=pl.col(key))
        both = pl.concat(
            [
                single.with_columns(options=pl.lit(None, pl.UInt32)),
                grouped.select(*shown, "options"),
            ]
        )
        ordered = both.sort(
            [sorter, pl.col("coin"), pl.col("exchange"), pl.col("name"), pl.col("row")],
            descending=[wanted.descending, False, False, False, False],
            nulls_last=True,
        )
        return ordered, found.height, left_out

    def find(self, exchange: str, section: str, symbol: str) -> dict[str, object] | None:
        found = self.rows.filter(
            pl.col("exchange") == exchange,
            pl.col("section") == section,
            pl.col("symbol") == symbol,
        )
        return found.row(0, named=True) if found.height else None

    def changes(self, exchange: str, section: str, symbol: str) -> list[tuple[str, str, str, str]]:
        """Older values: when they ended, what changed, before and after. Newest first."""
        versions = (
            query.table(self.data_root, exchange, history=True)
            .filter(pl.col("section") == section, pl.col("symbol") == symbol)
            .sort("valid_from")
            .to_dicts()
        )
        found: list[tuple[str, str, str, str]] = []
        for old, new in zip(versions, versions[1:], strict=False):
            until = plain(new["valid_from"]) or ""
            found += [
                (until, label, before or "nothing", after or "nothing")
                for _, label, before, after in differences(old, new)
            ]
        return found[::-1]


def differences(
    old: dict[str, object], new: dict[str, object]
) -> list[tuple[str, str, str | None, str | None]]:
    """What differs between two versions: the column (empty for an exchange's own
    field), its name, before and after."""
    common = [
        (name, LABELS[name], plain(old[name]), plain(new[name]))
        for name in LABELS
        if name not in HISTORY and old[name] != new[name]
    ]
    # A live value differs between versions without having been a change.
    live = through_ccxt.LIVE.get(str(new["exchange"]), frozenset())
    common = [item for item in common if item[0] not in live]
    # A record through CCXT is only the newest one, not the one of that time.
    if str(new["source"]).startswith("ccxt"):
        return common
    before = leaves(cast("str", old["everything"]))
    after = leaves(cast("str", new["everything"]))
    seen = {(decimal_or(a), decimal_or(b)) for _, _, a, b in common}
    own = [
        ("", name, before.get(name), after.get(name))
        for name in sorted(before.keys() | after.keys())
        if decimal_or(before.get(name)) != decimal_or(after.get(name))
        and (decimal_or(before.get(name)), decimal_or(after.get(name))) not in seen
    ]
    return common + own


def decimal_or(value: str | None) -> object:
    number = decimal(value)
    return value if number is None else number


class Saved:
    """The snapshot of the files as they are now."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self._lock = Lock()
        self._stamp: tuple[object, ...] | None = None
        self._snapshot: Snapshot | None = None

    def snapshot(self) -> Snapshot:
        stamp = tuple(
            (name, path.stat().st_mtime_ns if path.exists() else 0)
            for name in store.shown(self.data_root)
            if (path := store.path_of(self.data_root, name))
        )
        with self._lock:
            if self._snapshot is None or stamp != self._stamp:
                self._snapshot, self._stamp = Snapshot(self.data_root), stamp
            return self._snapshot
