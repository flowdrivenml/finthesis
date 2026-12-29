"""Read a typed number, and make number questions with new values each time."""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

_THOUSANDS = re.compile(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?")


def readings(typed: str, unit: str = "") -> list[float]:
    """Every value the text can fairly mean, or none when it is not a number.

    `unit` is what the page shows beside the field. A percent sign typed where
    the unit is already percent changes nothing; elsewhere it divides by 100.
    """
    text = typed.strip().replace("\u2212", "-")
    text = re.sub(r"[\s_\u00a0\u202f']", "", text)
    if len(text) > 64:
        return []
    scale = 1.0
    if text.endswith("%"):
        text = text[:-1]
        if unit != "%":
            scale = 0.01
    elif unit and text.lower().endswith(unit.lower()):
        text = text[: -len(unit)]
    if unit == "$":
        text = text.removeprefix("$")
    found: list[str] = []
    if "," in text:
        if _THOUSANDS.fullmatch(text):
            found.append(text.replace(",", ""))
        if text.count(",") == 1 and "." not in text:
            found.append(text.replace(",", "."))
    else:
        found.append(text)
    values: list[float] = []
    for item in found:
        if _NUMBER.fullmatch(item):
            value = float(item) * scale
            if math.isfinite(value):
                values.append(value)
    return values


def matches(typed: str, expected: float, unit: str = "") -> bool:
    return any(math.isclose(value, expected, rel_tol=1e-9) for value in readings(typed, unit))


def plain(value: Decimal) -> str:
    """12500 as "12,500" and 0.0004 as "0.0004", never in scientific form."""
    text = f"{value:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


@dataclass(frozen=True)
class Problem:
    values: dict[str, str]
    expected: float
    unit: str


def _sci_percent(rng: random.Random) -> Problem:
    digit, power = rng.randint(2, 9), rng.randint(2, 5)
    exact = Decimal(digit).scaleb(-power)
    return Problem(
        {"x": f"{digit}e-{power}", "decimal": plain(exact), "percent": plain(exact * 100)},
        float(exact * 100),
        "%",
    )


def _sci_plain(rng: random.Random) -> Problem:
    tenths, power = rng.choice([n for n in range(11, 100) if n % 10]), rng.choice([3, 4, 6, -3, -4])
    exact = Decimal(tenths).scaleb(power - 1)
    return Problem(
        {"x": f"{Decimal(tenths).scaleb(-1)}e{power}", "plain": plain(exact)}, float(exact), ""
    )


def _bps_percent(rng: random.Random) -> Problem:
    points = rng.choice([3, 5, 12, 15, 25, 40, 75, 120, 250])
    percent = Decimal(points).scaleb(-2)
    return Problem({"n": str(points), "percent": plain(percent)}, float(percent), "%")


def _standard_error(rng: random.Random) -> Problem:
    root = rng.choice([4, 5, 8, 10, 20, 25])
    error = Decimal(rng.choice([2, 3, 4, 5, 6])).scaleb(-1)
    spread = error * root
    return Problem(
        {"s": plain(spread), "n": str(root * root), "root": str(root), "se": plain(error)},
        float(error),
        "",
    )


def _funding(rng: random.Random) -> Problem:
    size = rng.choice([2000, 5000, 10000, 25000, 40000])
    points = rng.choice([1, 2, 3, 5])  # hundredths of a percent
    paid = Decimal(size) * Decimal(points).scaleb(-4)
    return Problem(
        {
            "size": plain(Decimal(size)),
            "rate": plain(Decimal(points).scaleb(-2)),
            "paid": plain(paid),
        },
        float(paid),
        "$",
    )


MAKERS: dict[str, Callable[[random.Random], Problem]] = {
    "sci-percent": _sci_percent,
    "sci-plain": _sci_plain,
    "bps-percent": _bps_percent,
    "standard-error": _standard_error,
    "funding": _funding,
}


def make(maker: str, seed: str) -> Problem:
    return MAKERS[maker](random.Random(seed))
