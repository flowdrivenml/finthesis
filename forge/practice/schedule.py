"""When a card returns. FSRS decides; this only feeds it whole local days."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta

from fsrs import Card as Memory
from fsrs import Rating as FsrsRating
from fsrs import Scheduler

from .states import Rating

# No steps of minutes: practice happens once a day. No random jitter: the same
# history must always give the same dates.
_SCHEDULER = Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)
_RATINGS = {"forgot": FsrsRating.Again, "hard": FsrsRating.Hard, "knew": FsrsRating.Good}


def _noon(day: date) -> datetime:
    # Noon UTC for a local day: summer time and time zones cannot move it.
    return datetime.combine(day, time(12), UTC)


def review(memory: Memory | None, rating: Rating, day: date) -> Memory:
    moment = _noon(day)
    if memory is None:
        memory = Memory(card_id=1, due=moment)
    elif memory.last_review and moment < memory.last_review:
        moment = memory.last_review  # the computer's clock went back
    return _SCHEDULER.review_card(memory, _RATINGS[rating], moment)[0]


def replay(history: Iterable[tuple[date, Rating]]) -> Memory | None:
    memory = None
    for day, rating in history:
        memory = review(memory, rating, day)
    return memory


def due_day(memory: Memory) -> date:
    return memory.due.astimezone(UTC).date()


def recall(memory: Memory, today: date) -> float:
    last = memory.last_review or _noon(today)
    return _SCHEDULER.get_card_retrievability(memory, max(_noon(today), last))


def days_until(memory: Memory | None, rating: Rating, today: date) -> int:
    """What the button says, taken from the method itself."""
    copy = None if memory is None else Memory.from_json(memory.to_json())
    return max(1, (due_day(review(copy, rating, today)) - today) // timedelta(days=1))
