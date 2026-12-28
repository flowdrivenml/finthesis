"""What each detail means: the names in ``details.toml``, its values and its units.

Values come in one comparable form: percentages as fractions, dates in ISO form,
funding in hours, yes or no as those words. Units are only given where the
exchange's documentation states them; otherwise there is none.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import cast

from forge.instruments.model import EXCHANGES
from forge.instruments.values import array, decimal, obj, parse, step

FILE = Path(__file__).with_name("details.toml")
NOT_EXPLAINED = "Not explained yet"
TECHNICAL = "Technical"
# Kinds of value that are compared as numbers.
NUMBERS = frozenset(("number", "amount", "money", "percent", "times", "hours"))


@dataclass(frozen=True)
class Name:
    """An exchange's own name for a detail, perhaps only in some sections."""

    field: str
    sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class Detail:
    id: str
    name: str
    about: str
    topic: str
    show: str
    column: str | None = None
    fields: Mapping[str, tuple[Name, ...]] = field(default_factory=dict[str, tuple[Name, ...]])
    # "none": 0 and -1 mean no limit, or not given.
    zero: str | None = None
    # "percent": the exchange sends 30 for 30%. "bips": hundredths of a percent.
    scale: str | None = None
    unit: str | None = None
    units: Mapping[str, str] = field(default_factory=dict[str, str])
    values: Mapping[str, Mapping[str, str]] = field(default_factory=dict[str, Mapping[str, str]])
    checked: tuple[str, ...] = ()

    @property
    def kind(self) -> str:
        """How it is filtered: number, date or text."""
        return "number" if self.show in NUMBERS else "date" if self.show == "date" else "text"


@dataclass(frozen=True)
class Catalogue:
    topics: tuple[str, ...]
    sets: Mapping[str, tuple[str, ...]]
    details: Mapping[str, Detail]
    # exchange and raw name to the details that use it.
    by_field: Mapping[tuple[str, str], tuple[tuple[Name, Detail], ...]]
    by_column: Mapping[str, Detail]
    # Market and column of a stock, ETF, index or forex list to name and explanation.
    lists: Mapping[tuple[str, str], tuple[str, str]] = field(
        default_factory=dict[tuple[str, str], tuple[str, str]]
    )

    def of(self, exchange: str, section: str, name: str) -> Detail | None:
        """The detail a raw field of this section belongs to."""
        for found, detail in self.by_field.get((exchange, name), ()):
            if not found.sections or section in found.sections:
                return detail
        return None


def _name(text: str) -> Name:
    sections, _, name = text.rpartition(":")
    return Name(name, tuple(sections.split("|")) if sections else ())


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _words(value: object) -> dict[str, str]:
    return {key: str(item) for key, item in obj(value).items()}


def _detail(raw: dict[str, object]) -> Detail:
    fields = {
        exchange: tuple(_name(str(item)) for item in array(items))
        for exchange, items in obj(raw.get("fields")).items()
    }
    return Detail(
        id=str(raw["id"]),
        name=str(raw["name"]),
        about=str(raw["about"]),
        topic=str(raw["topic"]),
        show=str(raw["show"]),
        column=_text(raw.get("column")),
        fields=fields,
        zero=_text(raw.get("zero")),
        scale=_text(raw.get("scale")),
        unit=_text(raw.get("unit")),
        units=_words(raw.get("units")),
        values={exchange: _words(words) for exchange, words in obj(raw.get("values")).items()},
        checked=tuple(str(link) for link in array(raw.get("checked"))),
    )


def load(path: Path = FILE) -> Catalogue:
    content = obj(tomllib.loads(path.read_text(encoding="utf-8")))
    details: dict[str, Detail] = {}
    by_field: dict[tuple[str, str], list[tuple[Name, Detail]]] = {}
    for raw in array(content["detail"]):
        detail = _detail(obj(raw))
        if detail.id in details:
            raise ValueError(f"Two details are called {detail.id}.")
        details[detail.id] = detail
        for exchange, items in detail.fields.items():
            for item in items:
                by_field.setdefault((exchange, item.field), []).append((item, detail))
    return Catalogue(
        tuple(str(topic) for topic in array(content["topics"])),
        {
            name: tuple(str(item) for item in array(ids))
            for name, ids in obj(content["sets"]).items()
        },
        details,
        {key: tuple(found) for key, found in by_field.items()},
        {detail.column: detail for detail in details.values() if detail.column},
        {
            (str(market), str(item["id"])): (str(item["name"]), str(item["about"]))
            for item in map(obj, array(content.get("list_detail")))
            for market in array(item["markets"])
        },
    )


@lru_cache(maxsize=1)
def catalogue() -> Catalogue:
    return load()


_YES = {"true": "yes", "yes": "yes", "enabled": "yes", "1": "yes"}
_NO = {"false": "no", "no": "no", "disabled": "no", "0": "no"}
# Exchanges that count seconds. The others count milliseconds.
_SECONDS = ("gateio",)


def _number(value: Decimal) -> str:
    return "0" if value == 0 else f"{value.normalize():f}"


def _date(exchange: str, value: str) -> str | None:
    number = decimal(value)
    if number is None:
        return value if value[:4].isdigit() else None
    if number <= 0:
        return None
    seconds = float(number) / (1 if exchange in _SECONDS else 1000)
    # Exchanges write the year 3000 for "never".
    return None if seconds >= 9e9 else datetime.fromtimestamp(seconds, UTC).isoformat()


def _list(value: str) -> str | None:
    try:
        items = array(parse(value))
    except ValueError:
        return value
    words: list[str] = []
    for item in items:
        if isinstance(item, Mapping):
            found = obj(cast("object", item))
            words.append(", ".join(f"{k} {v}" for k, v in found.items() if v not in ("", None)))
        elif isinstance(item, list):
            words += [str(inner) for inner in array(cast("object", item))]
        else:
            words.append(str(item))
    return "; ".join(dict.fromkeys(words)) or None


def value(detail: Detail, exchange: str, raw: str | None) -> str | None:
    """A raw value in the form all exchanges share, or None when there is none."""
    if raw is None or raw.strip() == "":
        return None
    if words := detail.values.get(exchange):
        return words.get(raw, raw)
    if detail.show == "date":
        return _date(exchange, raw)
    if detail.show == "yes/no":
        low = raw.lower()
        return _YES.get(low) or _NO.get(low) or raw
    if detail.show == "list":
        return _list(raw)
    if detail.show not in NUMBERS:
        return raw
    number = decimal(raw)
    if number is None:
        return raw
    if detail.zero == "none" and number in (0, -1):
        return None
    if detail.scale == "percent":
        number /= 100
    elif detail.scale == "bips":
        number /= 10_000
    elif detail.show == "hours" and exchange == "bybit":
        number /= 60
    elif detail.show == "hours" and exchange == "gateio":
        number /= 3600
    if detail.zero == "none" and number == 0:
        return None
    return _number(number)


_DECIMALS = ("szDecimals", "baseToken.szDecimals", "amount_precision", "precision")


def raw_value(detail: Detail, exchange: str, name: str, raw: str | None) -> str | None:
    """Like ``value``, for one named field: a few are written differently from their peers."""
    if name in _DECIMALS:
        # A number of decimal places: 2 means a step of 0.01.
        found = step(raw)
        return None if found is None else _number(found)
    # Gate.io's spot list alone sends a real percentage, in its field "fee".
    if exchange == "gateio" and name == "fee":
        number = decimal(raw)
        return None if number is None else _number(number / 100)
    if exchange == "gateio" and name == "is_call":
        return {"true": "call", "false": "put"}.get((raw or "").lower(), raw)
    return value(detail, exchange, raw)


# The unit of an order's quantity, from each exchange's documentation. A section
# that is not here has no stated unit.
_ORDERS = {
    "binance": {"spot": "base", "usdm": "base", "coinm": "contracts"},
    "bybit": {"spot": "base", "linear": "base", "option": "base"},
    "okx": {"SPOT": "base", "SWAP": "contracts", "FUTURES": "contracts", "OPTION": "contracts"},
    # Its documentation says coins for coin-margined futures too, but the figures
    # there (a smallest order of 1 BTCUSD) cannot be coins, so they get no unit.
    "bitget": {"USDT-FUTURES": "base", "USDC-FUTURES": "base"},
    "gateio": {
        "spot": "base",
        "futures_usdt": "contracts",
        "futures_btc": "contracts",
        "delivery_usdt": "contracts",
        "options": "contracts",
    },
}


def _order_unit(row: Mapping[str, object]) -> str | None:
    exchange, section = str(row["exchange"]), str(row["section"])
    if exchange == "hyperliquid":
        return "base"
    if exchange == "deribit":
        # Inverse futures and perpetuals are counted in USD, everything else in coins.
        inverse = row["type"] in ("perpetual", "future") and row["settle"] == row["base"]
        return "USD" if inverse else "base"
    if exchange not in EXCHANGES:
        # CCXT counts contracts for contracts, and coins otherwise.
        return "base" if row["type"] == "spot" else "contracts"
    return _ORDERS.get(exchange, {}).get(section)


def unit(detail: Detail, row: Mapping[str, object], name: str | None = None) -> str | None:
    """The unit beside an amount: a coin, ``contracts``, or money. None when not certain."""
    if detail.show not in ("amount", "money"):
        return None
    if detail.column == "contract_size":
        found = row.get("contract_size_unit")
        return str(found) if found else None
    exchange, section = str(row["exchange"]), str(row["section"])
    special = detail.units.get(f"{exchange}:{section}:{name}") if name else None
    if special is None and detail.column is None and detail.units:
        # A column-less detail may except one field of one section.
        special = next(
            (u for key, u in detail.units.items() if key.startswith(f"{exchange}:{section}:")), None
        )
    code = special or detail.unit or ("quote" if detail.show == "money" else "order")
    if code == "order":
        # Bitget documents the spot minimum as coins, and nothing else for spot.
        if exchange == "bitget" and section == "SPOT" and detail.column == "smallest_order":
            code = "base"
        else:
            code = _order_unit(row)
    if code in ("base", "quote"):
        found = row.get(code)
        return str(found) if found else None
    return code


def grouped(text: str) -> str:
    """An exact number with thousands separators."""
    sign = "-" if text.startswith("-") else ""
    whole, dot, part = text.removeprefix("-").partition(".")
    if not whole.isdigit():
        return text
    return f"{sign}{int(whole):,}{dot}{part}"


def words(show: str, value: str | None, unit: str | None = None) -> str:
    """A value in the common form as people read it. Nothing is rounded."""
    if value is None or value == "":
        return "—"
    number = decimal(value)
    if show == "date":
        try:
            return f"{datetime.fromisoformat(value):%-d %b %Y}"
        except ValueError:
            return value
    if show == "percent" and number is not None:
        return f"{_number(number * 100)}%"
    if show == "times" and number is not None:
        return f"{grouped(_number(number))}×"
    if show == "hours" and number is not None:
        return f"{_number(number)} {'hour' if number == 1 else 'hours'}"
    if show in NUMBERS and number is not None:
        text = grouped(value)
        return f"{text} {unit}" if unit else text
    if show == "yes/no":
        return value[:1].upper() + value[1:]
    if show == "list":
        items = value.split("; ")
        more = f", +{len(items) - 3} more" if len(items) > 3 else ""
        # Items with several parts keep a stronger separator.
        between = "; " if any(", " in item for item in items[:3]) else ", "
        return between.join(items[:3]) + more
    return value


# Columns whose stored words are lower case.
_CAPITAL = ("status", "type", "option")


def shown(detail: Detail | None, value: str | None, unit: str | None = None) -> str:
    """A common-form value of a detail as people read it. Without one, as it is."""
    if detail is None:
        return value or "—"
    text = words(detail.show, value, unit)
    return text[:1].upper() + text[1:] if detail.column in _CAPITAL else text
