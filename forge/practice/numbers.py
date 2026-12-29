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


def _n(value: Decimal | int) -> str:
    return plain(Decimal(value))


def _answer(values: dict[str, str], name: str, expected: Decimal | int, unit: str = "") -> Problem:
    return Problem({**values, name: _n(expected)}, float(expected), unit)


def _percent_bps(rng: random.Random) -> Problem:
    points = rng.choice([4, 10, 18, 30, 55, 150, 275])
    return _answer({"percent": _n(Decimal(points).scaleb(-2))}, "n", points)


def _thousandth(rng: random.Random) -> Problem:
    n = rng.choice([2, 5, 40, 75, 250, 800, 1500, 30000])
    return _answer({"n": _n(n)}, "value", Decimal(n).scaleb(-3))


def _lag(rng: random.Random) -> Problem:
    xs, t = rng.sample(range(10, 90), 5), rng.randint(2, 5)
    return _answer({"xs": ", ".join(map(str, xs)), "t": str(t)}, "value", xs[t - 2])


def _named(rng: random.Random, names: str, low: int, high: int) -> dict[str, int]:
    return {name: rng.randint(low, high) for name in names}


def _text(values: dict[str, int]) -> dict[str, str]:
    return {name: str(value) for name, value in values.items()}


def _dot(rng: random.Random) -> Problem:
    v = _named(rng, "abcd", 2, 9)
    return _answer(_text(v), "value", v["a"] * v["c"] + v["b"] * v["d"])


def _abs(rng: random.Random) -> Problem:
    a, b = rng.sample(range(1, 20), 2)
    return _answer({"a": str(min(a, b)), "b": str(max(a, b))}, "value", abs(a - b))


def _norm(rng: random.Random) -> Problem:
    a, b, length = rng.choice([(3, 4, 5), (6, 8, 10), (5, 12, 13), (8, 15, 17), (9, 12, 15)])
    a, b = a * rng.choice([1, -1]), b * rng.choice([1, -1])
    return _answer({"a": str(a), "b": str(b)}, "value", length)


def _one_norm(rng: random.Random) -> Problem:
    a, b = rng.randint(2, 9), -rng.randint(2, 9)
    return _answer({"a": str(a), "b": str(b)}, "value", a - b)


def _sum_squares(rng: random.Random) -> Problem:
    v = _named(rng, "abc", 1, 9)
    return _answer(_text(v), "value", sum(x * x for x in v.values()))


def _product(rng: random.Random) -> Problem:
    v = _named(rng, "abc", 2, 9)
    return _answer(_text(v), "value", math.prod(v.values()))


def _max(rng: random.Random) -> Problem:
    xs = rng.sample(range(-20, 40), 5)
    return _answer({"xs": ", ".join(map(str, xs))}, "value", max(xs))


def _argmax(rng: random.Random) -> Problem:
    xs = rng.sample(range(-20, 40), 5)
    return _answer({"xs": ", ".join(map(str, xs))}, "value", xs.index(max(xs)) + 1)


def _normal_sd(rng: random.Random) -> Problem:
    k = rng.randint(2, 12)
    return _answer({"var": str(k * k)}, "value", k)


def _log_rule(rng: random.Random) -> Problem:
    v = _named(rng, "ab", 2, 9)
    return _answer(_text(v), "value", v["a"] + v["b"])


def _derivative(rng: random.Random) -> Problem:
    v = _named(rng, "ab", 2, 9)
    return _answer(_text(v), "value", 2 * v["a"] * v["b"])


def _gradient(rng: random.Random) -> Problem:
    v = _named(rng, "axy", 2, 9)
    return _answer(_text(v), "value", 2 * v["a"] * v["y"])


def _integral(rng: random.Random) -> Problem:
    a = rng.randint(2, 12)
    return _answer({"a": str(a)}, "value", a * a)


def _ci_upper(rng: random.Random) -> Problem:
    mean, se = rng.randint(2, 40), rng.choice([1, 2, 3, 5])
    return _answer({"mean": str(mean), "se": str(se)}, "upper", mean + Decimal("1.96") * se)


def _variance(rng: random.Random) -> Problem:
    # Distances from the mean that sum to zero and whose squares divide exactly by n - 1.
    shape, total = rng.choice([((-2, 0, 2), 8), ((-3, 0, 0, 0, 3), 18), ((-4, 0, 4), 32)])
    mean, freedom = rng.randint(5, 20), len(shape) - 1
    xs = [mean + distance for distance in shape]
    rng.shuffle(xs)
    given = {"xs": ", ".join(map(str, xs)), "mean": str(mean)}
    given |= {"total": str(total), "freedom": str(freedom)}
    return _answer(given, "value", Decimal(total) / freedom)


def _median(rng: random.Random) -> Problem:
    xs = rng.sample(range(1, 60), 5)
    if xs[2] == sorted(xs)[2]:
        xs[2], xs[0] = xs[0], xs[2]
    given = {"xs": ", ".join(map(str, xs)), "sorted": ", ".join(map(str, sorted(xs)))}
    return _answer(given, "value", sorted(xs)[2])


def _correlation(rng: random.Random) -> Problem:
    r = Decimal(rng.choice([-8, -6, -5, -3, 2, 4, 7, 9])).scaleb(-1)
    sx, sy = rng.randint(2, 6), rng.randint(2, 6)
    return _answer({"cov": _n(r * sx * sy), "sx": str(sx), "sy": str(sy)}, "value", r)


def _false_alarms(rng: random.Random) -> Problem:
    n = rng.choice([20, 40, 100, 200, 500, 1000])
    return _answer({"n": _n(n)}, "value", n * Decimal("0.05"))


def _bonferroni(rng: random.Random) -> Problem:
    n = rng.choice([5, 10, 20, 25, 50, 100])
    return _answer({"n": str(n)}, "value", Decimal("0.05") / n)


def _conditional(rng: random.Random) -> Problem:
    high, percent = rng.choice([40, 60, 80, 120, 200]), rng.choice([35, 45, 55, 65, 70])
    return _answer({"high": str(high), "up": str(high * percent // 100)}, "value", percent, "%")


def _base_rate(rng: random.Random) -> Problem:
    tp, fp, percent = rng.choice(
        [(8, 32, 20), (9, 36, 20), (10, 30, 25), (5, 45, 10), (18, 12, 60), (6, 18, 25)]
    )
    return _answer({"tp": str(tp), "fp": str(fp)}, "value", percent, "%")


def _independent(rng: random.Random) -> Problem:
    p, q = rng.choice([10, 20, 30, 40, 50, 60]), rng.choice([5, 20, 30, 50, 70])
    return _answer({"p": str(p), "q": str(q)}, "value", Decimal(p * q) / 100, "%")


def _expected(rng: random.Random) -> Problem:
    win, loss = rng.choice([20, 40, 50, 100, 300]), rng.choice([20, 50, 80, 100, 200])
    p = rng.choice([30, 40, 60, 70, 80, 90])
    value = (Decimal(p) * win - (100 - p) * Decimal(loss)) / 100
    return _answer(
        {"win": str(win), "loss": str(loss), "p": str(p), "q": str(100 - p)}, "value", value, "$"
    )


def _transfer(rng: random.Random) -> Problem:
    speed, seconds = rng.choice([100, 200, 500, 2000]), rng.choice([3, 4, 8, 12, 30])
    return _answer({"size": _n(speed * seconds), "speed": _n(speed)}, "value", seconds)


def _bits(rng: random.Random) -> Problem:
    g = rng.choice([1, 2, 4, 10, 25, 40, 100])
    return _answer({"g": str(g)}, "value", g * 125)


def _table_size(rng: random.Random) -> Problem:
    rows, cols = rng.choice([1, 2, 5, 10, 50]), rng.choice([4, 6, 10, 20])
    return _answer({"rows": str(rows), "cols": str(cols)}, "value", rows * cols * 8)


def _round_trip(rng: random.Random) -> Problem:
    km = rng.choice([200, 1000, 3000, 5600, 9000, 17000])
    return _answer({"km": _n(km)}, "value", Decimal(km) / 100)


def _binary_search(rng: random.Random) -> Problem:
    n = rng.choice([100, 1000, 5000, 100_000, 1_000_000, 50_000_000])
    return _answer({"n": _n(n)}, "value", n.bit_length())


def _book(rng: random.Random) -> tuple[Decimal, Decimal, int]:
    mid = Decimal(rng.choice([100, 200, 500, 1000, 2000]))
    points = rng.choice([2, 4, 10, 20, 50])
    return mid, mid * points / 20000, points


def _spread_bps(rng: random.Random) -> Problem:
    mid, half, points = _book(rng)
    given = {"bid": _n(mid - half), "ask": _n(mid + half), "mid": _n(mid)}
    return _answer(given, "value", points)


def _mid(rng: random.Random) -> Problem:
    mid, half, _ = _book(rng)
    return _answer({"bid": _n(mid - half), "ask": _n(mid + half)}, "value", mid)


def _slippage(rng: random.Random) -> Problem:
    q, p1 = rng.choice([2, 10, 40, 100]), rng.randint(50, 500)
    p2 = p1 + rng.choice([1, 2, 3, 6])
    given = {"q": str(q), "half": str(q // 2), "p1": str(p1), "p2": str(p2)}
    return _answer(given, "value", Decimal(p1 + p2) / 2)


def _fees(rng: random.Random) -> Problem:
    size, points = rng.choice([1000, 5000, 20000, 50000]), rng.choice([2, 4, 5, 10])
    value = 2 * Decimal(size) * points / 10000
    return _answer({"size": _n(size), "rate": _n(Decimal(points).scaleb(-2))}, "value", value, "$")


def _notional(rng: random.Random) -> Problem:
    margin, lev = rng.choice([200, 500, 1000, 2500]), rng.choice([3, 5, 10, 20])
    return _answer({"margin": _n(margin), "lev": str(lev)}, "value", margin * lev, "$")


def _leverage(rng: random.Random) -> Problem:
    lev = rng.choice([2, 4, 5, 10, 20, 25, 50])
    return _answer({"lev": str(lev)}, "value", Decimal(100) / lev, "%")


def _trade(rng: random.Random) -> tuple[int, int, int]:
    q, entry = rng.randint(2, 20), rng.randint(50, 200)
    return q, entry, entry + rng.choice([-9, -6, -3, 4, 7, 12])


def _pnl(rng: random.Random, side: int) -> Problem:
    q, entry, leave = _trade(rng)
    given = {"q": str(q), "entry": str(entry), "exit": str(leave)}
    return _answer(given, "value", side * (leave - entry) * q, "$")


def _basis(rng: random.Random) -> Problem:
    spot, tenths = rng.choice([1000, 2000, 5000, 40000]), rng.choice([-8, -3, 2, 5, 12, 25])
    future = spot + spot * tenths // 1000
    return _answer({"spot": _n(spot), "future": _n(future)}, "value", Decimal(tenths) / 10, "%")


MAKERS: dict[str, Callable[[random.Random], Problem]] = {
    "sci-percent": _sci_percent,
    "sci-plain": _sci_plain,
    "bps-percent": _bps_percent,
    "standard-error": _standard_error,
    "funding": _funding,
    "percent-bps": _percent_bps,
    "thousandth": _thousandth,
    "lag": _lag,
    "dot": _dot,
    "abs": _abs,
    "norm": _norm,
    "one-norm": _one_norm,
    "sum-squares": _sum_squares,
    "product": _product,
    "max": _max,
    "argmax": _argmax,
    "normal-sd": _normal_sd,
    "log-rule": _log_rule,
    "derivative": _derivative,
    "gradient": _gradient,
    "integral": _integral,
    "ci-upper": _ci_upper,
    "variance": _variance,
    "median": _median,
    "correlation": _correlation,
    "false-alarms": _false_alarms,
    "bonferroni": _bonferroni,
    "conditional": _conditional,
    "base-rate": _base_rate,
    "independent": _independent,
    "expected": _expected,
    "transfer": _transfer,
    "bits": _bits,
    "table-size": _table_size,
    "round-trip": _round_trip,
    "binary-search": _binary_search,
    "spread-bps": _spread_bps,
    "mid": _mid,
    "slippage": _slippage,
    "fees": _fees,
    "notional": _notional,
    "leverage": _leverage,
    "basis": _basis,
    "pnl-long": lambda rng: _pnl(rng, 1),
    "pnl-short": lambda rng: _pnl(rng, -1),
}


def make(maker: str, seed: str) -> Problem:
    return MAKERS[maker](random.Random(seed))
