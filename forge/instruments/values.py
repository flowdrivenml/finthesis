"""Exchange values kept exactly: numbers stay text until they become exact decimals."""

import json
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import cast

_NUMBER = re.compile(r"-?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?")
# Nanoseconds are a signed 64-bit count. Exchanges use the year 3000 for "never".
_LAST_NS = 9_000_000_000 * 1_000_000_000
_MULTIPLIED = re.compile(r"^(1000000|100000|10000|1000|1M)(?=[A-Za-z])")
_THOUSAND = re.compile(r"^k(?=[A-Z])")
_OTHER_NAMES = {"XBT": "BTC"}


class Number(str):
    """A JSON number, as the exchange wrote it."""


def parse(content: str | bytes) -> object:
    return json.loads(content, parse_float=Number, parse_int=Number, parse_constant=Number)


def dump(value: object) -> str:
    """Compact JSON. Numbers are written back exactly as they arrived."""
    if isinstance(value, Number):
        return str(value)
    if isinstance(value, Mapping):
        items = cast("Mapping[str, object]", value).items()
        return "{" + ",".join(f"{json.dumps(k)}:{dump(v)}" for k, v in items) + "}"
    if isinstance(value, list):
        return "[" + ",".join(dump(v) for v in cast("list[object]", value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def obj(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def array(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def records(value: object) -> list[dict[str, object]]:
    """A list the answer must contain. Anything else is a failed answer."""
    if not isinstance(value, list):
        raise ValueError("The answer has no list of instruments.")
    return [obj(item) for item in cast("list[object]", value)]


def text(value: object) -> str | None:
    return str(value).strip() or None if isinstance(value, str) else None


def required(value: object) -> str:
    found = text(value)
    if found is None:
        raise ValueError("A required text is missing.")
    return found


def decimal(value: object) -> Decimal | None:
    if not isinstance(value, str) or not _NUMBER.fullmatch(value.strip()):
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def exact(value: object) -> Decimal | None:
    """The value when it fits Decimal128(38, 18) without rounding."""
    number = value if isinstance(value, Decimal) else decimal(value)
    if number is None:
        return None
    if number == 0:
        return Decimal(0)
    if number.adjusted() >= 20:
        return None
    _, digits, exponent = number.as_tuple()
    zeros = len(digits) - len("".join(map(str, digits)).rstrip("0"))
    return number if cast("int", exponent) + zeros >= -18 else None


def positive(value: object) -> Decimal | None:
    """Zero and negative mean the exchange gives no value."""
    number = exact(value)
    return number if number is not None and number > 0 else None


def step(places: object) -> Decimal | None:
    """A step from a number of decimal places: 2 means 0.01."""
    number = decimal(places)
    if number is None or number != int(number) or not 0 <= number <= 18:
        return None
    return Decimal(1).scaleb(-int(number))


def _time(value: object, unit: int) -> int | None:
    number = decimal(value)
    if number is None or number <= 0:
        return None
    nanoseconds = int(number) * unit
    return nanoseconds if nanoseconds < _LAST_NS else None


def milliseconds(value: object) -> int | None:
    return _time(value, 1_000_000)


def seconds(value: object) -> int | None:
    return _time(value, 1_000_000_000)


def coin(base: str, *, thousands: bool = False) -> tuple[str, Decimal]:
    """The name used to find a coin everywhere, and how many coins one unit is."""
    multiplier = Decimal(1)
    name = base
    if match := _MULTIPLIED.match(name):
        multiplier = Decimal(1_000_000 if match[1] == "1M" else int(match[1]))
        name = name[match.end() :]
    elif thousands and _THOUSAND.match(name):
        multiplier, name = Decimal(1000), name[1:]
    return _OTHER_NAMES.get(name, name), multiplier


def meaning(value: object) -> object:
    """A form in which equal meaning is equal: 0.10 is 0.1, labelled lists have no order."""
    if isinstance(value, Mapping):
        items = cast("Mapping[str, object]", value).items()
        return {key: meaning(item) for key, item in items}
    if isinstance(value, list):
        found = [meaning(item) for item in cast("list[object]", value)]
        if found and all(isinstance(item, dict) for item in found):
            return sorted(found, key=lambda item: json.dumps(item, sort_keys=True))
        return found
    if (number := decimal(value)) is not None:
        return "#0" if number == 0 else f"#{number.normalize()}"
    return value


def same(first: str, second: str) -> bool:
    return first == second or meaning(parse(first)) == meaning(parse(second))
