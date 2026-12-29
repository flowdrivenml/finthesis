"""Every card is correct: numbers are worked out again, and all code is run."""

from __future__ import annotations

import io
import math
import re
import shutil
import sqlite3
import subprocess
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

import numpy as np
import pandas as _pandas  # pyright: ignore[reportMissingTypeStubs]
import pytest

from forge.practice import numbers
from forge.practice.cards import SUBJECTS, Card, builtin

pd: Any = _pandas  # pandas types are not the point of these checks

CARDS = builtin().cards
MONEY = pytest.approx


def test_every_card_has_a_short_plain_form() -> None:
    assert {card.subject for card in CARDS.values()} == set(SUBJECTS)
    for card in CARDS.values():
        assert card.question and card.answer, card.id
        if card.subject == "statistics":
            assert card.source and card.source_name, card.id


def _f(text: str) -> float:
    return float(text.replace(",", "").rstrip("%"))


def _list(text: str) -> list[float]:
    return [float(x) for x in text.split(", ")]


def _search_steps(n: int) -> int:
    """The most comparisons any search of a sorted list of n takes, found by halving."""
    steps, left = 0, n
    while left:
        left //= 2
        steps += 1
    return steps


# Each recalculates the answer only from what the card shows the person.
NUMBERS: dict[str, Callable[[dict[str, str]], float]] = {
    "sci-percent": lambda g: _f(g["x"]) * 100,
    "sci-plain": lambda g: _f(g["x"]),
    "bps-percent": lambda g: _f(g["n"]) / 100,
    "percent-bps": lambda g: _f(g["percent"]) * 100,
    "thousandth": lambda g: _f(g["n"]) / 1000,
    "lag": lambda g: _list(g["xs"])[int(g["t"]) - 2],
    "dot": lambda g: float(np.dot([_f(g["a"]), _f(g["b"])], [_f(g["c"]), _f(g["d"])])),
    "abs": lambda g: abs(_f(g["a"]) - _f(g["b"])),
    "norm": lambda g: float(np.linalg.norm([_f(g["a"]), _f(g["b"])])),
    "one-norm": lambda g: float(np.linalg.norm([_f(g["a"]), _f(g["b"])], 1)),
    "sum-squares": lambda g: sum(_f(g[k]) ** 2 for k in "abc"),
    "product": lambda g: float(np.prod([_f(g[k]) for k in "abc"])),
    "max": lambda g: sorted(_list(g["xs"]))[-1],
    "argmax": lambda g: float(np.argmax(_list(g["xs"]))) + 1,
    "normal-sd": lambda g: math.sqrt(_f(g["var"])),
    "log-rule": lambda g: math.log(math.exp(_f(g["a"])) * math.exp(_f(g["b"]))),
    "derivative": lambda g: round(
        (_f(g["a"]) * (_f(g["b"]) + 1e-4) ** 2 - _f(g["a"]) * (_f(g["b"]) - 1e-4) ** 2) / 2e-4, 6
    ),
    "gradient": lambda g: round(
        _f(g["a"]) * ((_f(g["y"]) + 1e-4) ** 2 - (_f(g["y"]) - 1e-4) ** 2) / 2e-4, 6
    ),
    "integral": lambda g: round(
        sum(2 * (i + 0.5) * _f(g["a"]) / 1000 for i in range(1000)) * _f(g["a"]) / 1000, 6
    ),
    "ci-upper": lambda g: _f(g["mean"]) + 1.96 * _f(g["se"]),
    "variance": lambda g: float(np.var(_list(g["xs"]), ddof=1)),
    "median": lambda g: float(np.median(_list(g["xs"]))),
    "correlation": lambda g: _f(g["cov"]) / (_f(g["sx"]) * _f(g["sy"])),
    "false-alarms": lambda g: sum([0.05] * int(_f(g["n"]))),
    "bonferroni": lambda g: 0.05 / _f(g["n"]),
    "conditional": lambda g: _f(g["up"]) / _f(g["high"]) * 100,
    "base-rate": lambda g: _f(g["tp"]) / (_f(g["tp"]) + _f(g["fp"])) * 100,
    "independent": lambda g: _f(g["p"]) / 100 * _f(g["q"]) / 100 * 100,
    "expected": lambda g: _f(g["p"]) / 100 * _f(g["win"]) - (1 - _f(g["p"]) / 100) * _f(g["loss"]),
    "standard-error": lambda g: _f(g["s"]) / math.sqrt(_f(g["n"])),
    "transfer": lambda g: _f(g["size"]) / _f(g["speed"]),
    "bits": lambda g: _f(g["g"]) * 1e9 / 8 / 1e6,
    "table-size": lambda g: _f(g["rows"]) * 1e6 * _f(g["cols"]) * 8 / 1e6,
    "round-trip": lambda g: 2 * _f(g["km"]) / 200,
    "binary-search": lambda g: _search_steps(int(_f(g["n"]))),
    "funding": lambda g: _f(g["size"]) * _f(g["rate"]) / 100,
    "spread-bps": lambda g: (
        (_f(g["ask"]) - _f(g["bid"])) / ((_f(g["ask"]) + _f(g["bid"])) / 2) * 1e4
    ),
    "mid": lambda g: (_f(g["ask"]) + _f(g["bid"])) / 2,
    "slippage": lambda g: (
        (int(g["half"]) * _f(g["p1"]) + int(g["half"]) * _f(g["p2"])) / int(g["q"])
    ),
    "fees": lambda g: sum(_f(g["size"]) * _f(g["rate"]) / 100 for _ in ("open", "close")),
    "notional": lambda g: _f(g["margin"]) * _f(g["lev"]),
    "leverage": lambda g: 100 / _f(g["lev"]),
    "pnl-long": lambda g: _f(g["q"]) * _f(g["exit"]) - _f(g["q"]) * _f(g["entry"]),
    "pnl-short": lambda g: _f(g["q"]) * _f(g["entry"]) - _f(g["q"]) * _f(g["exit"]),
    "basis": lambda g: (_f(g["future"]) - _f(g["spot"])) / _f(g["spot"]) * 100,
}


@pytest.mark.parametrize(
    "card", [c for c in CARDS.values() if c.kind == "number"], ids=lambda c: c.id
)
def test_number_cards_are_computed_again(card: Card) -> None:
    for turn in range(200):
        problem = numbers.make(card.maker, f"{card.id}:{turn}")
        card.question.format(**problem.values)
        card.answer.format(**problem.values)
        expected = NUMBERS[card.maker](problem.values)
        assert problem.expected == MONEY(expected), problem.values
        # Every other number shown in the answer is the same value or was given.
        if card.maker == "sci-percent":
            assert _f(problem.values["decimal"]) == MONEY(expected / 100)
        if card.maker == "median":
            assert _list(problem.values["sorted"]) == sorted(_list(problem.values["xs"]))
        if card.maker == "variance":
            xs = _list(problem.values["xs"])
            assert _f(problem.values["mean"]) == MONEY(sum(xs) / len(xs))
            assert _f(problem.values["total"]) == MONEY(
                sum((x - sum(xs) / len(xs)) ** 2 for x in xs)
            )
            assert int(problem.values["freedom"]) == len(xs) - 1


# Formulas: each against code that does what its answer says in words.

numpy: Any = np  # its stubs leave several results untyped
X: Any = np.array([3.0, -1.0, 4.0, 1.5, 9.0, 2.5])
Y: Any = np.array([2.0, 0.5, 5.0, 1.0, 7.0, 4.0])


def _argmin_fits() -> None:
    design = np.column_stack([np.ones(len(X)), X])
    best: Any = numpy.linalg.lstsq(design, Y, rcond=None)[0]

    def loss(b: Any) -> float:
        return float(((Y - design @ b) ** 2).sum())

    for step in ([0.01, 0], [-0.01, 0], [0, 0.01], [0, -0.01]):
        assert loss(best + step) > loss(best)


def _ridge() -> None:
    design: Any = np.column_stack([X, Y])
    lam = 2.0
    target = X - Y + 1
    best: Any = numpy.linalg.solve(design.T @ design + lam * np.eye(2), design.T @ target)

    def loss(b: Any) -> float:
        return float(((target - design @ b) ** 2).sum() + lam * (b**2).sum())

    for step in ([0.01, 0], [-0.01, 0], [0, 0.01], [0, -0.01]):
        assert loss(best + step) > loss(best)


def _moments() -> None:
    values, chances = np.array([1.0, 2.0, 10.0]), np.array([0.5, 0.3, 0.2])
    mean = sum(v * p for v, p in zip(values, chances, strict=True))
    draws = np.repeat(values, (chances * 10).astype(int))
    assert mean == MONEY(draws.mean())
    assert ((draws - mean) ** 2).mean() == MONEY(numpy.var(draws))
    assert ((X - X.mean()) * (Y - Y.mean())).mean() == MONEY(numpy.cov(X, Y, ddof=0)[0, 1])


def _returns() -> None:
    p = pd.Series([100.0, 110.0, 99.0])
    simple = (p - p.shift(1)) / p.shift(1)
    assert np.allclose(simple[1:], [0.10, -0.10])
    logs = np.log(p / p.shift(1))[1:]
    assert logs.sum() == MONEY(math.log(99 / 100))
    assert (1 + simple[1:]).prod() == MONEY(0.99)


def _sharpe() -> None:
    r, free = np.array([0.02, -0.01, 0.03]), np.array([0.001, 0.001, 0.001])
    excess = [a - b for a, b in zip(r, free, strict=True)]
    mean = sum(excess) / 3
    spread = math.sqrt(sum((e - mean) ** 2 for e in excess) / 3)
    shown: Any = r - free
    assert mean / spread == MONEY(float(shown.mean() / shown.std()))


def _line() -> None:
    fitted: Any = numpy.polyfit(X, Y, 1)
    b, a = float(fitted[0]), float(fitted[1])
    errors: Any = Y - (a + b * X)
    assert abs(float(errors.mean())) < 1e-9 and abs(float((errors * X).mean())) < 1e-9


def _moving() -> None:
    x = pd.Series(X)
    for t in range(2, len(X)):
        assert x.rolling(3).mean()[t] == MONEY(sum(X[t - k] for k in range(3)) / 3)
    m = X[0]
    smooth = pd.Series(X).ewm(alpha=0.3, adjust=False).mean()
    for t in range(1, len(X)):
        m = 0.3 * X[t] + 0.7 * m
        assert smooth[t] == MONEY(m)


def _t() -> None:
    mu = 1.0
    se = X.std(ddof=1) / math.sqrt(len(X))
    assert (X.mean() - mu) / se == MONEY((X - mu).mean() / (X.std(ddof=1) / len(X) ** 0.5))


def _losses() -> None:
    assert ((Y - X) ** 2).mean() == MONEY(sum((y - x) ** 2 for x, y in zip(X, Y, strict=True)) / 6)

    def loss(y: int, p: float) -> float:
        return -(y * math.log(p) + (1 - y) * math.log(1 - p))

    assert loss(1, 0.9) == MONEY(-math.log(0.9)) and loss(0, 0.9) == MONEY(-math.log(0.1))
    assert loss(0, 0.999) > 10 * loss(0, 0.5) * 0.9 > 0


def _mean() -> None:
    assert sum(X) / len(X) == MONEY(X.mean())


FORMULAS: dict[str, Callable[[], None]] = {
    "math-mean": _mean,
    "math-argmin": _argmin_fits,
    "math-expectation": _moments,
    "math-variance": _moments,
    "math-covariance": _moments,
    "math-return": _returns,
    "math-log-return": _returns,
    "math-sharpe": _sharpe,
    "math-regression": _line,
    "math-moving-average": _moving,
    "math-ewma": _moving,
    "math-t-statistic": _t,
    "math-mse": _losses,
    "math-cross-entropy": _losses,
    "math-ridge": _ridge,
}


def test_every_formula_card_is_proved() -> None:
    assert {c.id for c in CARDS.values() if c.kind == "formula"} == set(FORMULAS)


@pytest.mark.parametrize("identity", FORMULAS)
def test_formula_cards(identity: str) -> None:
    FORMULAS[identity]()


# Code: every piece runs.


def _run(code: str, **given: object) -> dict[str, Any]:
    scope: dict[str, Any] = {"np": np, "pd": pd, "math": math, **given}
    exec(code, scope)  # the cards' own code, run only here
    return scope


def _options(card: Card, expected: Any, **given: Any) -> None:
    """Only the right line gives what the formula gives."""
    values = [eval(option, {"np": np, "pd": pd, **given}) for option in card.options]
    same = [
        np.shape(v) == np.shape(expected) and np.allclose(v, expected, equal_nan=True)
        for v in values
    ]
    assert same == [i == card.right for i in range(len(card.options))]


def _sum_code(card: Card) -> None:
    design = np.array([[1.0, 2.0], [1.0, -1.0], [1.0, 0.5]])
    b, y = np.array([0.5, 1.0]), np.array([4.0, -3.0, 2.0])
    formula = sum((y[i] - design[i] @ b) ** 2 for i in range(len(y)))
    _options(card, formula, X=design, y=y, b=b)


def _variance_code(card: Card) -> None:
    mean = sum(X) / len(X)
    _options(card, sum((v - mean) ** 2 for v in X) / len(X), x=X)


def _log_code(card: Card) -> None:
    p = pd.Series([100.0, 110.0, 99.0, 120.0])
    expected = [np.nan] + [math.log(p[t] / p[t - 1]) for t in range(1, len(p))]
    _options(card, expected, p=p)


def _moving_code(card: Card) -> None:
    expected = [np.nan, np.nan] + [sum(X[t - k] for k in range(3)) / 3 for t in range(2, len(X))]
    _options(card, expected, x=pd.Series(X))


def _cumprod(card: Card) -> None:
    wealth = _run(card.code)["wealth"]
    r = [0.10, -0.10, 0.05]
    grown: list[float] = []
    money = 1.0
    for each in r:
        money *= 1 + each
        grown.append(money)
    assert np.allclose(wealth, grown)  # the right option
    assert not np.allclose(wealth, np.cumsum(r))
    assert not np.allclose(wealth, np.cumsum(r) / np.arange(1, 4))
    assert card.options[card.right].startswith("The growth")
    assert grown[1] == MONEY(0.99)


def _python_prints(card: Card) -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        _run(card.code)
    printed = out.getvalue().strip()
    assert [printed == option for option in card.options] == [
        i == card.right for i in range(len(card.options))
    ], printed


def _sql_prints(card: Card) -> None:
    with sqlite3.connect(":memory:") as db:
        rows = db.execute(card.code).fetchall()
    printed = ", ".join(
        "(" + ", ".join("NULL" if v is None else repr(v) for v in row) + ")" for row in rows
    )
    assert [printed == option for option in card.options] == [
        i == card.right for i in range(len(card.options))
    ], printed


CODE: dict[str, Callable[[Card], None]] = {
    "math-sum-code": _sum_code,
    "math-variance-code": _variance_code,
    "math-log-return-code": _log_code,
    "math-moving-average-code": _moving_code,
    "code-cumprod": _cumprod,
}


@pytest.mark.parametrize(
    "card", [c for c in CARDS.values() if c.kind == "code"], ids=lambda c: c.id
)
def test_code_cards(card: Card, tmp_path: Path) -> None:
    if card.id in CODE:
        CODE[card.id](card)
    elif card.id.startswith("code-sql-"):
        _sql_prints(card)
    elif card.id.startswith("code-rust-"):
        rustc = shutil.which("rustc")
        if not rustc:
            pytest.skip("Rust is not installed, so this Rust card cannot be run")
        source = tmp_path / "card.rs"
        source.write_text(card.code)
        subprocess.run(
            [rustc, "--edition", "2021", "-o", tmp_path / "card", source],
            check=True,
            capture_output=True,
        )
        printed = subprocess.run([tmp_path / "card"], check=True, capture_output=True, text=True)
        assert card.options[card.right] == printed.stdout.strip()
        assert card.options.count(printed.stdout.strip()) == 1
    else:
        _python_prints(card)


# Mistakes: the lines as written are wrong, and changing only the named line makes them
# right. So that line is a mistake and the others are not.

CLOSE: Any = pd.Series([100.0, 110.0, 99.0, 105.0, 103.0, 120.0, 118.0, 130.0])


def _later_prices_do_not_matter(lines: str, name: str, price: str = "close") -> bool:
    """A value decided at a step must not change when only later prices change."""
    full = _run(lines, **{price: CLOSE})[name]
    for t in range(1, len(CLOSE) - 1):
        cut = _run(lines, **{price: CLOSE[: t + 1]})[name]
        if not np.allclose(cut.astype(float), full[: t + 1].astype(float), equal_nan=True):
            return False
    return True


def _profit_is_tradable(lines: str) -> bool:
    profit = _run(lines, close=CLOSE)["profit"]
    ret = CLOSE / CLOSE.shift(1) - 1
    decided_before = (ret.shift(1) > 0).astype(int) * ret
    return bool(np.allclose(profit[2:], decided_before[2:]))


def _sql(lines: str, setup: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(":memory:") as db:
        db.executescript(setup)
        return db.execute(lines).fetchall()


def _fails_or(check: Callable[[str], bool]) -> Callable[[str], bool]:
    def safe(lines: str) -> bool:
        try:
            return check(lines)
        except (ZeroDivisionError, ValueError, NameError, AssertionError):
            return False

    return safe


class _Rows:
    def __init__(self) -> None:
        self.frame = pd.DataFrame({"time": [3, 1, 2], "price": [30.0, 10.0, 20.0]})


def _round_trip_fee(s: str) -> bool:
    return _run(s, entry_price=100.0, exit_price=110.0, quantity=2.0, rate=0.001)["net"] == MONEY(
        20 - (200 + 220) * 0.001
    )


def _short(s: str) -> bool:
    given = {"entry_price": 100.0, "exit_price": 90.0, "quantity": 2.0}
    return all(_run(s, side=side, **given)["profit"] == MONEY(side * -20.0) for side in (1, -1))


def _except(s: str) -> bool:
    try:
        return _run(s, text="broken").get("price") != 0.0
    except ValueError:
        return True


FIXES: dict[str, tuple[str, Callable[[str], bool]]] = {
    "bugs-look-ahead": ("profit = signal.shift(1) * ret", _profit_is_tradable),
    "bugs-shift-back": (
        "signal = past > 0",
        lambda s: _later_prices_do_not_matter(s, "signal"),
    ),
    "bugs-full-sample": (
        "mean = x.expanding().mean()",
        lambda s: _later_prices_do_not_matter(s, "score", "x"),
    ),
    "bugs-centered": (
        "smooth = close.rolling(3).mean()",
        lambda s: _later_prices_do_not_matter(s, "signal"),
    ),
    "bugs-backfill": (
        "x = x.ffill()",
        lambda s: (
            list(_run(s, x=pd.Series([50.0, np.nan, 200.0]))["signal"]) == [False, False, True]
        ),
    ),
    "bugs-leak": (
        "mean, std = train.mean(), train.std()",
        lambda s: np.allclose(
            _run(s, x=np.r_[np.arange(80.0), np.full(20, 1e6)])["train_z"].mean(), 0
        ),
    ),
    "bugs-range": (
        "for i in range(1, n + 1):",
        lambda s: _run(s, n=10)["total"] == 55,
    ),
    "bugs-window": (
        "last = x[-window:]",
        lambda s: _run(s, x=list(range(100)))["average"] == sum(range(80, 100)) / 20,
    ),
    "bugs-floor": ("average = total / count", lambda s: _run(s, prices=[1, 2])["average"] == 1.5),
    "bugs-percent": (
        "fee = value * fee_percent / 100",
        lambda s: _run(s, price=100.0, quantity=10.0)["fee"] == MONEY(1.0),
    ),
    "bugs-short": ("profit = side * move * quantity", _short),
    "bugs-compound": (
        "total = (1 + returns).prod() - 1",
        lambda s: _run(s, prices=pd.Series([100.0, 110.0, 99.0]))["total"] == MONEY(-0.01),
    ),
    "bugs-annualise": (
        "yearly = daily * days ** 0.5",
        lambda s: _run(s, returns=np.array([0.01, -0.01]))["yearly"] == MONEY(0.01 * 365**0.5),
    ),
    "bugs-unsorted": (
        'frame = rows.sort_values("time").reset_index(drop=True)',
        lambda s: list(_run(s, load_rows=lambda: _Rows().frame)["change"][1:]) == [10.0, 10.0],
    ),
    "bugs-remove-loop": (
        "for value in list(values):",
        lambda s: _run(s, values=[0, 0, 1, 0, 0])["values"] == [1],
    ),
    "bugs-float-compare": (
        "matches = math.isclose(paid, total)",
        lambda s: _run(s)["matches"] is True,
    ),
    "bugs-sql-fanout": (
        "JOIN fees f ON f.market = t.market AND f.day = t.day",
        lambda s: (
            len(
                _sql(
                    s,
                    "CREATE TABLE trades(id, qty, market, day);"
                    "CREATE TABLE fees(market, fee, day);"
                    "INSERT INTO trades VALUES (1, 5, 'a', 2);"
                    "INSERT INTO fees VALUES ('a', 0.1, 1), ('a', 0.2, 2);",
                )
            )
            == 1
        ),
    ),
    "bugs-sql-null": (
        "WHERE filled_at IS NULL",
        lambda s: (
            _sql(
                s, "CREATE TABLE orders(id, filled_at);INSERT INTO orders VALUES (1, NULL), (2, 5);"
            )
            == [(1,)]
        ),
    ),
    "bugs-fee-once": ("fees = (entry_price + exit_price) * quantity * rate", _round_trip_fee),
    "bugs-except": ("    raise", _except),
}


def test_every_mistake_card_is_proved() -> None:
    assert {c.id for c in CARDS.values() if c.kind == "mistake"} == set(FIXES)


@pytest.mark.parametrize("identity", FIXES)
def test_the_mistake_is_one_and_only_in_that_line(identity: str) -> None:
    card, (fix, check) = CARDS[identity], FIXES[identity]
    check = _fails_or(check)
    lines = list(card.lines)
    assert not check("\n".join(lines)), "as written it must be wrong"
    lines[card.right] = fix
    assert check("\n".join(lines)), "with only that line changed it must be right"


def test_a_word_card_never_gives_its_word_in_the_meaning() -> None:
    for card in CARDS.values():
        if card.kind == "word":
            words = [w for w in re.findall(r"[a-z]+", card.question.lower()) if len(w) > 4]
            stems = [w[: max(5, len(w) - 3)] for w in words if w not in ("without", "extent")]
            assert not [s for s in stems if s in card.answer.lower()], card.id


def test_no_card_asks_the_same_thing_twice() -> None:
    asked = [(c.question, c.formula, c.code, c.lines) for c in CARDS.values()]
    assert len(set(asked)) == len(asked)


def test_each_subject_has_its_first_cards() -> None:
    wanted = {"math": 60, "statistics": 30, "code": 25, "bugs": 20}
    wanted |= {"computers": 20, "markets": 20, "words": 30, "explaining": 10}
    for subject, least in wanted.items():
        assert sum(c.subject == subject for c in CARDS.values()) >= least, subject


@pytest.mark.parametrize(
    "typed, unit, expected",
    [
        ("0.04", "", 0.04),
        ("0,04", "", 0.04),
        ("4e-2", "", 0.04),
        (" 4E-2 ", "", 0.04),
        ("4%", "", 0.04),
        ("4", "%", 4),
        ("4 %", "%", 4),
        ("\u22125", "", -5),
        ("3 200 000", "", 3_200_000),
        ("3,200,000", "", 3_200_000),
        ("12,500", "", 12_500),
        (".5", "", 0.5),
        ("1e-12", "", 1e-12),
        ("7e15", "", 7e15),
        ("$12.5", "$", 12.5),
    ],
)
def test_numbers_as_people_type_them(typed: str, unit: str, expected: float) -> None:
    assert numbers.matches(typed, expected, unit)


@pytest.mark.parametrize(
    "typed", ["", "four", "1..2", "nan", "inf", "1e999", "2+2", "__", "9" * 99]
)
def test_nonsense_is_not_a_number(typed: str) -> None:
    assert numbers.readings(typed) == []


def test_near_is_not_right() -> None:
    assert not numbers.matches("0.041", 0.04)
    assert not numbers.matches("0.04", 4, "%"), "0.04 percent is not 4 percent"
    assert not numbers.matches("1e-12", 2e-12)
