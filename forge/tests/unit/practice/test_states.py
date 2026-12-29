"""Every state and why. Saving, reading or claiming alone never makes anything Known."""

from __future__ import annotations

from datetime import date, timedelta

from forge.practice.states import Answered, Rating, judge

START = date(2026, 1, 1)


def history(*answers: tuple[int, Rating]) -> list[Answered]:
    return [Answered(START + timedelta(days=d), r, f"{d:04d}") for d, r in answers]


def at(answers: list[Answered], day: int, **more: object) -> tuple[str, str]:
    found = judge(answers, today=START + timedelta(days=day), **more)  # pyright: ignore
    return found.state, found.reason


def test_saved_is_only_met() -> None:
    assert at([], 0) == ("met", "saved")
    assert at([], 0, claims=["0000"], used=True) == ("met", "saved")


def test_known_needs_three_days_over_three_weeks() -> None:
    assert at(history((0, "knew")), 0) == ("learning", "learning")
    assert at(history((0, "knew"), (0, "knew"), (0, "knew"), (21, "knew")), 21)[0] == "learning"
    assert at(history((0, "knew"), (5, "knew"), (20, "knew")), 20)[0] == "learning"
    assert at(history((0, "knew"), (5, "hard"), (21, "knew")), 21) == ("known", "known")


def test_used_needs_known_first() -> None:
    assert at(history((0, "knew")), 0, used=True)[0] == "learning"
    assert at(history((0, "knew"), (5, "knew"), (21, "knew")), 21, used=True) == ("used", "used")


def test_fading_by_time_or_by_a_wrong_answer() -> None:
    known = history((0, "knew"), (5, "knew"), (21, "knew"))
    assert at(known, 90, recall=0.6) == ("fading", "old")
    assert at(known, 90, recall=0.6, used=True) == ("fading", "old")
    wrong = history((0, "knew"), (5, "knew"), (21, "knew"), (40, "forgot"))
    assert at(wrong, 40) == ("fading", "forgot_known")
    assert at(history((0, "forgot")), 0) == ("learning", "wrong")
    back = history((0, "knew"), (5, "knew"), (21, "knew"), (40, "forgot"), (41, "knew"))
    assert at(back, 41, recall=0.99) == ("learning", "learning")


def test_a_claim_counts_only_after_the_next_right_answer() -> None:
    one = history((3, "knew"))
    assert at(one, 3, claims=["0002"]) == ("known", "claimed")
    assert at(one, 3, claims=["0004"])[0] == "learning", "answered before it was claimed"
    assert at(history((3, "forgot")), 3, claims=["0002"])[0] == "learning"
    lost = history((3, "forgot"), (4, "knew"))
    assert at(lost, 4, claims=["0002"])[0] == "learning", "one try only"


def test_the_reason_carries_the_numbers() -> None:
    found = judge(
        history((0, "knew"), (7, "knew"), (21, "knew"), (35, "knew")),
        today=START + timedelta(days=40),
    )
    assert (found.times, found.span_days, found.ago_days) == (4, 35, 5)


def test_a_clock_set_back_gives_no_negative_time() -> None:
    assert judge(history((30, "knew")), today=START).ago_days == 0
