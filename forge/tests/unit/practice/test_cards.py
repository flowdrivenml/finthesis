"""Every card is correct: numbers are worked out again, and all code is run."""

from __future__ import annotations

import io
import math
import re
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


def _percent(text: str) -> float:
    return float(text.replace(",", "").rstrip("%"))


@pytest.mark.parametrize(
    "card", [c for c in CARDS.values() if c.kind == "number"], ids=lambda c: c.id
)
def test_number_cards_are_computed_again(card: Card) -> None:
    for turn in range(200):
        problem = numbers.make(card.maker, f"{card.id}:{turn}")
        given = problem.values
        card.question.format(**given)
        card.answer.format(**given)
        if card.maker == "sci-percent":
            expected = float(given["x"]) * 100
            assert float(given["decimal"]) == MONEY(float(given["x"]))
            assert _percent(given["percent"]) == MONEY(expected)
        elif card.maker == "sci-plain":
            expected = float(given["x"])
            assert float(given["plain"].replace(",", "")) == MONEY(expected)
        elif card.maker == "bps-percent":
            expected = int(given["n"]) / 100
            assert float(given["percent"]) == MONEY(expected)
        elif card.maker == "standard-error":
            spread, n = float(given["s"]), int(given["n"])
            expected = spread / math.sqrt(n)
            assert int(given["root"]) ** 2 == n
            assert float(given["se"]) == MONEY(expected)
        elif card.maker == "funding":
            expected = float(given["size"].replace(",", "")) * float(given["rate"]) / 100
            assert float(given["paid"].replace(",", "")) == MONEY(expected)
        else:
            raise AssertionError(f"{card.maker} has no check")
        assert problem.expected == MONEY(expected)


def _run(code: str, **given: object) -> dict[str, Any]:
    scope: dict[str, Any] = {"np": np, "pd": pd, **given}
    exec(code, scope)  # the cards' own code, run only here
    return scope


def _sum_code(card: Card) -> None:
    X = np.array([[1.0, 2.0], [1.0, -1.0], [1.0, 0.5]])
    b, y = np.array([0.5, 1.0]), np.array([4.0, -3.0, 2.0])
    formula = sum((y[i] - X[i] @ b) ** 2 for i in range(len(y)))
    values = [eval(option, {"np": np, "X": X, "y": y, "b": b}) for option in card.options]
    assert [bool(np.isclose(v, formula)) for v in values] == [
        i == card.right for i in range(len(card.options))
    ]


def _cumprod(card: Card) -> None:
    scope = _run(card.code)
    wealth = scope["wealth"]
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


def _look_ahead(card: Card) -> None:
    close: Any = pd.read_csv(io.StringIO("c\n100\n110\n99\n105\n103\n120\n"))["c"]
    changed: Any = close.copy()
    changed.iloc[-1] = 50.0

    def positions(lines: list[str], prices: Any) -> dict[str, Any]:
        return _run("\n".join(lines), close=prices)

    # Held over the last day, the position was decided with that day's own close.
    one, other = positions(list(card.lines), close), positions(list(card.lines), changed)
    assert one["signal"].iloc[-1] != other["signal"].iloc[-1]
    assert np.allclose(one["profit"], (one["ret"] * one["signal"]), equal_nan=True)
    # With only the named line changed, today's profit no longer depends on today's signal.
    fixed = list(card.lines)
    fixed[card.right] = "profit = signal.shift(1) * ret"
    held = positions(fixed, close)
    assert np.allclose(
        held["profit"].iloc[1:], held["signal"].iloc[:-1].values * held["ret"].iloc[1:]
    )
    # The other two lines are plain returns and a plain signal.
    assert np.allclose(one["ret"].iloc[1:], close.values[1:] / close.values[:-1] - 1)
    assert card.right == 2


PROOFS = {"math-sum-code": _sum_code, "code-cumprod": _cumprod, "bugs-look-ahead": _look_ahead}


def test_every_card_with_code_is_proved() -> None:
    with_code = {c.id for c in CARDS.values() if c.code or c.options or c.lines}
    assert with_code == set(PROOFS)


@pytest.mark.parametrize("identity", PROOFS)
def test_code_cards(identity: str) -> None:
    PROOFS[identity](CARDS[identity])


def test_formulas_use_no_unsafe_commands() -> None:
    unsafe = re.compile(r"\\(href|url|includegraphics|html[A-Za-z]*|def|gdef|let)\b")
    for card in CARDS.values():
        for tex in (card.formula, *(part.tex for part in card.part)):
            assert len(tex) < 600 and not unsafe.search(tex), card.id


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
