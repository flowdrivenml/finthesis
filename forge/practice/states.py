"""What is known. Always worked out from the answers, never typed in or stored.

Every limit is here and nowhere else.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

KNOWN_RIGHT_DAYS = 3  # right on at least this many different days,
KNOWN_SPAN_DAYS = 21  # the first and last of them at least this far apart
FADING_BELOW = 0.85  # FSRS chance of remembering it today

type State = Literal["met", "learning", "known", "used", "fading"]
type Rating = Literal["forgot", "hard", "knew"]
type Reason = Literal[
    "saved", "wrong", "forgot_known", "learning", "known", "claimed", "used", "old"
]


@dataclass(frozen=True)
class Answered:
    day: date
    rating: Rating
    at: str  # sorts in the order things happened


@dataclass(frozen=True)
class Judged:
    state: State
    reason: Reason
    times: int = 0  # right answers since the last Forgot
    span_days: int = 0  # between the first and last of them
    ago_days: int = 0  # since the last answer


def judge(
    answers: Sequence[Answered],
    *,
    today: date,
    claims: Sequence[str] = (),
    used: bool = False,
    recall: float | None = None,
) -> Judged:
    """The state of one idea.

    `claims` are the times the person said "I already know this". A claim counts
    only when the next answer after it is right. `recall` is the lowest FSRS
    chance of remembering today among the idea's asked cards.
    """
    if not answers:
        return Judged("met", "saved")
    streak: list[Answered] = []
    claimed = earned = was_known = False
    waiting = sorted(claims)
    for answer in answers:
        fresh_claim = False
        while waiting and waiting[0] <= answer.at:
            waiting.pop(0)
            fresh_claim = True
        if answer.rating == "forgot":
            streak, claimed, earned = [], False, False
            continue
        streak.append(answer)
        claimed = claimed or fresh_claim
        days = {item.day for item in streak}
        span = (max(days) - min(days)).days
        earned = len(days) >= KNOWN_RIGHT_DAYS and span >= KNOWN_SPAN_DAYS
        was_known = was_known or earned or claimed
    days = {item.day for item in streak}
    span = (max(days) - min(days)).days if days else 0
    ago = max(0, (today - answers[-1].day).days)

    def say(state: State, reason: Reason) -> Judged:
        return Judged(state, reason, len(streak), span, ago)

    if answers[-1].rating == "forgot":
        return say("fading", "forgot_known") if was_known else say("learning", "wrong")
    faded = recall is not None and recall < FADING_BELOW
    if was_known and faded:
        return say("fading", "old")
    if earned or claimed:
        if used:
            return say("used", "used")
        return say("known", "known" if earned else "claimed")
    return say("learning", "learning")
