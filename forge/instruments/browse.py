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

from forge.instruments import details, query, store, through_ccxt
from forge.instruments.model import COLUMNS, GONE, HISTORY
from forge.instruments.values import array, decimal, dump, obj, parse

# The common columns that are offered, in this order. Identity and history are not.
_COLUMNS = (
    "type", "section", "symbol", "base", "quote", "settle", "coin", "coin_multiplier", "status",
    "listed", "expires", "delisted", "strike", "option", "price_step", "size_step",
    "smallest_order", "smallest_order_value", "contract_size", "contract_size_unit",
    "max_leverage", "funding_hours", "maker_fee", "taker_fee",
)  # fmt: skip
# Their names, from the one file of names.
LABELS = {column: details.catalogue().by_column[column].name for column in _COLUMNS}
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
    # Only these, by exchange, section and symbol: a person's own part of the list.
    only: frozenset[tuple[str, str, str]] | None = None


@dataclass(frozen=True)
class Key:
    """What a saved column, filter or link names.

    ``detail`` or ``detail@unit``, a common column by its old name, or
    ``exchange:field`` for an exchange's own, which keeps its raw values.
    """

    detail: details.Detail | None = None
    exchange: str = ""
    name: str = ""
    unit: str = ""

    @property
    def amount(self) -> bool:
        return self.detail is not None and self.detail.show in ("amount", "money")


def read_key(key: str) -> Key:
    catalogue = details.catalogue()
    if ":" in key:
        exchange, _, name = key.partition(":")
        if not name:
            raise ValueError(f"Unknown detail: {key}")
        return Key(exchange=exchange, name=name)
    plain_key, _, unit = key.partition("@")
    found = catalogue.details.get(plain_key) or catalogue.by_column.get(plain_key)
    if found is None:
        raise ValueError(f"Unknown detail: {key}")
    return Key(found, unit=unit)


@dataclass
class Selection:
    rows: pl.DataFrame
    # How many were left out for lacking a filtered detail, or counting it differently.
    left_out: int = 0
    # Filters or sorting that need one unit chosen, with the units there are.
    needs: dict[str, list[str]] = field(default_factory=dict[str, list[str]])


@dataclass
class Listing:
    rows: pl.DataFrame
    total: int
    left_out: int
    needs: dict[str, list[str]]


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
        self._details: dict[str, pl.Series] = {}
        self._units: dict[str, pl.Series] = {}

    @cached_property
    def history(self) -> pl.DataFrame:
        """Every version of every instrument on show."""
        # Without the stored name: crypto rows are named from their pair.
        return query.table(self.data_root, history=True).drop("name")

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

    @cached_property
    def present(self) -> tuple[dict[str, set[str]], dict[tuple[str, str], bool]]:
        """Which exchanges have each detail here, and each own field that has no
        explanation, with whether all its values are numbers.

        One pass over every record, which also reads the details that have no column.
        """
        catalogue = details.catalogue()
        explained: dict[str, set[str]] = {}
        unexplained: dict[tuple[str, str], bool] = {}
        for column, detail in catalogue.by_column.items():
            found = self.rows.filter(pl.col(column).is_not_null())["exchange"].unique()
            if found.len():
                explained[detail.id] = set(found)
        columns: dict[str, list[str | None]] = {
            detail.id: [None] * self.rows.height
            for detail in catalogue.details.values()
            if not detail.column
        }
        sections = self.rows["section"].to_list()
        positions: dict[str, list[int]] = {}
        for index, exchange in enumerate(self.rows["exchange"].to_list()):
            positions.setdefault(exchange, []).append(index)
        for exchange, rows in positions.items():
            records = self.own(exchange)
            for index in rows:
                for name, value in records[index].items():
                    detail = catalogue.of(exchange, sections[index], name)
                    if detail is None:
                        numeric = unexplained.get((exchange, name), True)
                        unexplained[exchange, name] = numeric and decimal(value) is not None
                    elif not detail.column and columns[detail.id][index] is None:
                        common = details.raw_value(detail, exchange, name, value)
                        if common is not None:
                            columns[detail.id][index] = common
                            explained.setdefault(detail.id, set()).add(exchange)
        self._details = {name: pl.Series(name, found, pl.String) for name, found in columns.items()}
        return explained, unexplained

    def values(self, key: str) -> pl.Series:
        """One detail for every row."""
        wanted = read_key(key)
        if wanted.detail is None:
            if wanted.exchange not in self.exchanges:
                raise ValueError(f"Unknown detail: {key}")
            found = [r.get(wanted.name) for r in self.own(wanted.exchange)]
            return pl.Series(key, found, pl.String)
        detail = wanted.detail
        if detail.column:
            return self.rows[detail.column]
        _ = self.present
        return self._details[detail.id]

    def units(self, key: str) -> pl.Series:
        """The unit of an amount for every row; empty where it is not certain."""
        detail = read_key(key).detail
        if detail is None or detail.show not in ("amount", "money"):
            return pl.Series([None] * self.rows.height, dtype=pl.String)
        if detail.id not in self._units:
            columns = ("exchange", "section", "type", "base", "quote", "settle")
            rows = self.rows.select(*columns, "contract_size_unit").iter_rows(named=True)
            found: list[str | None] = []
            for row in rows:
                name = None
                if detail.units:
                    record = self.own(str(row["exchange"]))[len(found)]
                    names = detail.fields.get(str(row["exchange"]), ())
                    name = next((n.field for n in names if n.field in record), None)
                found.append(details.unit(detail, row, name))
            self._units[detail.id] = pl.Series(detail.id, found, pl.String)
        return self._units[detail.id]

    def kind(self, key: str) -> str:
        wanted = read_key(key)
        if wanted.detail:
            return wanted.detail.kind
        return next((kind for k, _, _, kind in self.fields if k == key), "text")

    def comparable(self, key: str) -> pl.Series:
        """The values in the form they are compared and sorted in."""
        values = self.values(key)
        if values.dtype != pl.String:
            return values
        kind = self.kind(key)
        if kind == "number":
            return values.cast(pl.Float64, strict=False)
        if kind == "date" and read_key(key).detail:
            return values.str.to_datetime(time_unit="ns", time_zone="UTC", strict=False)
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

    def _one_unit(self, key: str, among: pl.Series) -> tuple[pl.Series, list[str]]:
        """The rows whose amounts may be compared with each other, or the units to
        choose from. Coins, contracts and money are never compared."""
        everyone = pl.Series([True] * self.rows.height, dtype=pl.Boolean)
        units = self.units(key)
        if chosen := read_key(key).unit:
            return (units == chosen).fill_null(False), []
        having = among & self.values(key).is_not_null()
        # The most frequent first, so that the likely choice is at the top.
        counted = units.filter(having).drop_nulls().value_counts(name="count")
        known = counted.sort("count", units.name, descending=[True, False])[units.name].to_list()
        if len(known) == 1:
            return (units == known[0]).fill_null(False), []
        if known:
            return everyone, known
        # No unit is certain: fine within one exchange, never across them.
        single = self.rows["exchange"].filter(having).n_unique() <= 1
        return everyone if single else ~everyone, []

    def select(self, wanted: Wanted) -> Selection:
        """The matching rows."""
        keep = pl.Series([True] * self.rows.height, dtype=pl.Boolean)
        if wanted.only is not None:
            names = [name for _, _, name in wanted.only]
            likely = self.rows.filter(pl.col("symbol").is_in(names))
            mine = [
                row
                for row, *key in likely.select("row", "exchange", "section", "symbol").iter_rows()
                if tuple(key) in wanted.only
            ]
            keep = self.rows["row"].is_in(mine)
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
        needs: dict[str, list[str]] = {}
        # Amounts last, so that their units are those of what is otherwise chosen.
        for chosen in sorted(wanted.filters, key=lambda f: read_key(f.key).amount):
            result = self._matches(chosen)
            if read_key(chosen.key).amount:
                comparable, choose = self._one_unit(chosen.key, passes)
                if choose:
                    needs[chosen.key] = choose
                    continue
                result = pl.select(
                    pl.when(comparable).then(result).otherwise(pl.lit(None, pl.Boolean))
                ).to_series()
            lacking |= result.is_null()
            passes &= result.fill_null(False)
            # Left out only for lacking a detail when nothing else rules it out.
            keep &= result.fill_null(True)
        return Selection(self.rows.filter(passes), int((keep & lacking).sum()), needs)

    def listing(self, wanted: Wanted) -> Listing:
        """Instruments, with options drawn together by exchange and coin, sorted."""
        selection = self.select(wanted)
        found, needs = selection.rows, selection.needs
        key = wanted.sort
        sorter = pl.col("name")
        if key not in ("name", "exchange", "type", "status") and read_key(key).amount:
            chosen = pl.Series([False] * self.rows.height, dtype=pl.Boolean)
            chosen = chosen.scatter(found["row"], True) if found.height else chosen
            comparable, choose = self._one_unit(key, chosen)
            if choose:
                needs[key], key = choose, "name"
            else:
                every = pl.select(pl.when(comparable).then(self.comparable(key))).to_series()
                found = found.with_columns(sorter=every.gather(found["row"]))
                sorter = pl.col("sorter")
        elif key != "name":
            every = self.rows[key] if key == "exchange" else self.comparable(key)
            found = found.with_columns(sorter=every.gather(found["row"]))
            sorter = pl.col("sorter")
        if "sorter" not in found.columns:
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
        return Listing(ordered, found.height, selection.left_out, needs)

    def find(self, exchange: str, section: str, symbol: str) -> dict[str, object] | None:
        found = self.rows.filter(
            pl.col("exchange") == exchange,
            pl.col("section") == section,
            pl.col("symbol") == symbol,
        )
        return found.row(0, named=True) if found.height else None

    def changes(
        self, exchange: str, section: str, symbol: str, *, formatted: bool = False
    ) -> list[tuple[str, str, str, str]]:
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
            for item in differences(old, new):
                before, after = item.before, item.after
                if formatted:
                    before, after = item.read(old, before), item.read(new, after)
                found.append((until, item.label, before or "nothing", after or "nothing"))
        return found[::-1]


@dataclass(frozen=True)
class Difference:
    # The common column, or the exchange's own field.
    field: str
    label: str
    before: str | None
    after: str | None
    own: bool = False

    def read(self, row: dict[str, object], value: str | None) -> str | None:
        """One side as people read it, with the unit that row counts in."""
        if value is None:
            return None
        catalogue = details.catalogue()
        if not self.own:
            found = catalogue.by_column.get(self.field)
            return details.shown(found, value, found and details.unit(found, row))
        exchange = str(row["exchange"])
        found = catalogue.of(exchange, str(row["section"]), self.field)
        if found is None:
            return value
        common = details.raw_value(found, exchange, self.field, value)
        return details.shown(found, common, details.unit(found, row, self.field))


def differences(old: dict[str, object], new: dict[str, object]) -> list[Difference]:
    """What differs between two versions of one instrument."""
    common = [
        Difference(name, LABELS[name], plain(old[name]), plain(new[name]))
        for name in LABELS
        if name not in HISTORY and old[name] != new[name]
    ]
    exchange = str(new["exchange"])
    # A live value differs between versions without having been a change.
    live = through_ccxt.LIVE.get(exchange, frozenset())
    common = [item for item in common if item.field not in live]
    # A record through CCXT is only the newest one, not the one of that time.
    if str(new["source"]).startswith("ccxt"):
        return common
    before = leaves(cast("str", old["everything"]))
    after = leaves(cast("str", new["everything"]))
    seen = {(decimal_or(item.before), decimal_or(item.after)) for item in common}
    changed = {item.field for item in common}
    own: list[Difference] = []
    for name in sorted(before.keys() | after.keys()):
        pair = (decimal_or(before.get(name)), decimal_or(after.get(name)))
        if pair[0] == pair[1] or pair in seen:
            continue
        found = details.catalogue().of(exchange, str(new["section"]), name)
        # The column already told this.
        if found and found.column in changed:
            continue
        label = found.name if found else name
        own.append(Difference(name, label, before.get(name), after.get(name), own=True))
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
