from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from forge.practice import cards
from forge.practice.errors import PracticeError
from forge.practice.models import PracticeIdeaFields
from forge.practice.service import Moved, Practice

from .conftest import Clock
from .helpers import answer, right_response

CARD = "stat-p-value"


def mine(practice: Practice, **fields: object) -> str:
    return practice.add(PracticeIdeaFields.model_validate({"subject": "math", **fields}))


def test_the_first_day_has_two_new_questions_and_no_answers(practice: Practice) -> None:
    today = practice.today()
    assert len(today.items) == 2 and today.question and today.question.new
    assert today.question.reveal is None
    assert practice.today().items == today.items


def test_the_person_answers_before_anything_is_shown(practice: Practice) -> None:
    question = practice.ask(card=CARD)
    with pytest.raises(PracticeError):
        practice.check(CARD, question.turn, "   ")
    with pytest.raises(PracticeError):
        practice.rate(CARD, question.turn, "knew")
    shown = practice.check(CARD, question.turn, "luck alone")
    assert shown.reveal and shown.reveal.correct is None
    assert [c.rating for c in shown.reveal.choices] == ["forgot", "hard", "knew"]
    days = [c.days for c in shown.reveal.choices]
    assert days == sorted(days) and days[0] >= 1
    practice.rate(CARD, question.turn, "knew")
    due = practice.ideas().ideas[0]
    assert (due.id, due.state) == ("p-value", "learning")


@pytest.mark.parametrize("card", ["math-sci-percent", "math-sum-code", "bugs-look-ahead"])
def test_wrong_or_skipped_can_only_be_forgot(practice: Practice, card: str) -> None:
    question = practice.ask(card=card)
    right = right_response(practice, question)
    wrong = "12345" if question.kind == "number" else str((int(right) + 1) % 3)
    shown = practice.check(card, 0, wrong)
    assert shown.reveal and shown.reveal.correct is False
    assert [c.rating for c in shown.reveal.choices] == ["forgot"]
    with pytest.raises(PracticeError):
        practice.rate(card, 0, "knew")
    # A second try does not replace the first answer.
    again = practice.check(card, 0, right)
    assert again.reveal and again.reveal.correct is False


def test_unreadable_numbers_do_not_use_up_the_answer(practice: Practice) -> None:
    practice.ask(card="math-sci-percent")
    with pytest.raises(PracticeError, match="not a number"):
        practice.check("math-sci-percent", 0, "a few")
    assert practice.ask(card="math-sci-percent").reveal is None


def test_new_numbers_after_each_answer_but_not_on_reload(practice: Practice, clock: Clock) -> None:
    seen: list[str] = []
    for _ in range(6):
        question = practice.ask(card="math-sci-percent")
        assert practice.ask(card="math-sci-percent").question == question.question
        seen.append(question.question)
        answer(practice, "math-sci-percent")
        clock.days(1)
    assert len(set(seen)) > 2


def test_two_tabs_and_double_clicks_count_once(practice: Practice, tmp_path: Path) -> None:
    first = practice.ask(card=CARD)
    other = Practice(tmp_path, clock=practice.clock)
    practice.check(CARD, first.turn, "one")
    assert other.check(CARD, first.turn, "two").reveal.response == "one"  # pyright: ignore
    practice.rate(CARD, first.turn, "knew")
    other.rate(CARD, first.turn, "forgot")
    other.rate(CARD, first.turn, "knew")
    assert [a.rating for a in practice.idea("p-value").history] == ["knew"]
    with pytest.raises(Moved):
        other.check(CARD, first.turn, "late")


def test_undo_takes_back_the_last_answer_and_keeps_history(
    practice: Practice, tmp_path: Path
) -> None:
    before = practice.today()
    card = before.question.card  # pyright: ignore
    answer(practice, card)
    assert practice.today().can_undo and practice.today().items[0].done
    practice.undo()
    practice.undo()  # only the last one
    after = practice.today()
    assert not after.items[0].done and not after.can_undo
    assert after.question and after.question.reveal is None and after.question.turn == 1
    with sqlite3.connect(tmp_path / "practice.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM answer").fetchone() == (1,)


def test_midnight_is_the_persons_own(practice: Practice, clock: Clock) -> None:
    clock.now = clock.now.replace(hour=23, minute=59)
    answer(practice, CARD)
    assert practice.today().day == "2026-03-01"
    clock.now += timedelta(minutes=2)
    today = practice.today()
    assert today.day == "2026-03-02" and not today.can_undo and not today.hand.done


@pytest.mark.parametrize(
    "start, zone",
    [("2026-03-28 23:30", "Europe/Berlin"), ("2026-10-24 23:30", "Europe/Berlin")],
)
def test_summer_time_does_not_move_a_day(tmp_path: Path, start: str, zone: str) -> None:
    clock = Clock(start, zone)
    practice = Practice(tmp_path, clock=clock)
    shown = answer(practice, CARD)
    days = shown.reveal.choices[-1].days  # pyright: ignore
    clock.days(days - 1)
    assert CARD not in [i.card for i in practice.today().items if i.done]
    assert CARD not in [i.card for i in practice.today().items]
    clock.days(1)
    assert CARD in [i.card for i in practice.today().items]


def test_another_time_zone_and_a_wrong_clock(practice: Practice, clock: Clock) -> None:
    answer(practice, CARD)
    clock.now = clock.now.astimezone(ZoneInfo("Pacific/Honolulu"))
    assert practice.idea("p-value").why.ago_days == 0
    clock.days(-400)
    today = practice.today()
    assert CARD in [i.card for i in today.items], "a card from the future is due now"
    answer(practice, CARD)
    assert practice.idea("p-value").why.ago_days == 0


def test_a_month_away_is_a_normal_small_set(practice: Practice, clock: Clock) -> None:
    for card in practice.deck.cards:
        answer(practice, card)
        clock.days(1)
    clock.days(40)
    today = practice.today()
    assert len(today.items) == 5
    order = list(practice.deck.cards)
    assert order.index(today.items[0].card) < 6, "the oldest come first"


def test_at_most_two_new_a_day_even_after_answering(practice: Practice) -> None:
    for _ in range(2):
        answer(practice, practice.today().question.card)  # pyright: ignore
    assert practice.today().question is None
    practice.switch("math", False)
    assert practice.today().question is None and len(practice.today().items) == 2


def test_known_comes_only_from_answers_over_time(practice: Practice, clock: Clock) -> None:
    for wait in (0, 3, 9, 25):
        clock.days(wait)
        answer(practice, CARD)
    idea = practice.idea("p-value")
    assert (idea.state, idea.why.reason, idea.why.times, idea.why.span_days) == (
        "known",
        "known",
        4,
        37,
    )
    practice.use("p-value", "used", "My momentum notebook")
    assert practice.idea("p-value").state == "used"
    clock.days(900)
    assert practice.idea("p-value").state == "fading"
    answer(practice, CARD, "forgot")
    assert practice.idea("p-value").why.reason == "forgot_known"


def test_writing_saving_and_claiming_never_make_anything_known(practice: Practice) -> None:
    identity = mine(practice, name="Kurtosis", words="How heavy the tails are.")
    practice.edit("p-value", PracticeIdeaFields(words="About luck."))
    practice.claim(identity)
    practice.use(identity, "example", "An example")
    assert {i.state for i in practice.ideas().ideas} == {"met"}
    assert practice.idea(identity).claimed
    answer(practice, "own-" + identity)
    assert practice.idea(identity).state == "used", "claimed, used, and answered right"


def test_an_own_idea_is_asked_from_tomorrow_or_at_once_on_request(
    practice: Practice, clock: Clock
) -> None:
    identity = mine(practice, name="Kurtosis")
    assert "own-" + identity not in [i.card for i in practice.today().items]
    assert practice.ask(idea=identity).card == "own-" + identity
    clock.days(1)
    assert practice.today().items[0].card == "own-" + identity


def test_a_claimed_new_card_is_counted_when_right(practice: Practice) -> None:
    answer(practice, CARD, claim=True)
    assert practice.idea("p-value").why.reason == "claimed"


def test_merge_and_undo(practice: Practice) -> None:
    identity = mine(practice, name="P value of a test", words="Luck.", subject="statistics")
    answer(practice, "own-" + identity)
    answer(practice, CARD)
    assert len(practice.ideas().ideas) == 2
    practice.merge(identity, "p-value")
    one = practice.idea("p-value")
    assert [i.id for i in practice.ideas().ideas] == ["p-value"]
    assert len(one.history) == 2 and one.words == "Luck." and one.cards == 2
    assert practice.ideas(search="of a test").total == 1
    assert practice.idea(identity).id == "p-value"
    with pytest.raises(PracticeError):
        practice.merge("p-value", identity)
    practice.unmerge(identity)
    assert len(practice.ideas().ideas) == 2 and len(practice.idea("p-value").history) == 1


def test_a_corrected_card_keeps_its_progress(tmp_path: Path, clock: Clock) -> None:
    deck = cards.builtin()
    answer(Practice(tmp_path, clock=clock), CARD)
    fixed = deck.cards[CARD].model_copy(update={"question": "Reworded?"})
    later = Practice(
        tmp_path,
        clock=clock,
        deck=cards.Deck(ideas=deck.ideas, cards={**deck.cards, CARD: fixed}),
    )
    question = later.ask(card=CARD)
    assert question.question == "Reworded?" and question.turn == 1 and not question.new


def test_subjects_off_are_not_asked_and_the_number_can_be_off(practice: Practice) -> None:
    assert practice.waiting() == 0 and not practice.store.exists()
    practice.today()
    assert practice.waiting() == 2
    for subject in cards.SUBJECTS:
        practice.switch(subject, subject == "words")
    assert [i.card for i in practice.today().items] == ["words-robust", "words-conditional"]
    practice.badge(False)
    assert practice.waiting() == 0


def test_a_word_card_asks_both_ways_without_giving_itself_away(practice: Practice) -> None:
    one = answer(practice, "words-robust")
    two = practice.ask(card="words-robust")
    assert not one.reverse and two.reverse
    assert "robust" not in two.question.lower() and not two.name
    assert practice.check("words-robust", 1, "robust to").reveal.answer == "robust to"  # pyright: ignore


def test_a_broken_file_is_kept_and_named(practice: Practice, tmp_path: Path) -> None:
    path = tmp_path / "practice.sqlite"
    for content in (b"not a database at all" * 100, b""):
        path.write_bytes(content)
        fresh = Practice(tmp_path)
        with pytest.raises(PracticeError, match="not changed or replaced"):
            fresh.today()
        assert path.read_bytes() == content


def test_a_newer_file_is_left_alone(practice: Practice, tmp_path: Path) -> None:
    practice.today()
    with sqlite3.connect(tmp_path / "practice.sqlite") as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(PracticeError, match="newer"):
        practice.today()


def test_a_crash_or_full_disk_saves_all_or_nothing(
    practice: Practice, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    practice.ask(card=CARD)
    practice.check(CARD, 0, "words")

    def fail(*args: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(practice, "_replay", fail)
    with pytest.raises(PracticeError, match="Nothing was saved"):
        practice.rate(CARD, 0, "knew")
    monkeypatch.undo()
    assert practice.idea("p-value").history == []
    practice.rate(CARD, 0, "knew")
    assert len(practice.idea("p-value").history) == 1


def test_the_file_is_private(practice: Practice, tmp_path: Path) -> None:
    practice.today()
    assert (tmp_path / "practice.sqlite").stat().st_mode & 0o077 == 0


def test_ten_thousand_ideas_and_a_hundred_thousand_answers_stay_quick(
    practice: Practice, tmp_path: Path, clock: Clock
) -> None:
    practice.today()
    start = datetime(2025, 1, 1)
    with sqlite3.connect(tmp_path / "practice.sqlite") as db:
        db.executemany(
            "INSERT INTO idea VALUES (?, ?, '2025-01-01')",
            ((f"u{i}", f'{{"name": "Idea {i}", "subject": "math"}}') for i in range(10_000)),
        )
        db.executemany(
            "INSERT INTO answer (card, idea, turn, at, day, response, correct, gave_up, rating)"
            " VALUES (?, ?, ?, ?, ?, 'x', NULL, 0, 'knew')",
            (
                (
                    f"own-u{i}",
                    f"u{i}",
                    turn,
                    (start + timedelta(days=turn * 30)).isoformat(),
                    (start + timedelta(days=turn * 30)).date().isoformat(),
                )
                for i in range(10_000)
                for turn in range(10)
            ),
        )
    practice.ideas()  # the schedule is worked out once, then saved
    began = time.perf_counter()
    found = practice.ideas(search="Idea 42", state="known")
    elapsed = time.perf_counter() - began
    assert found.total == 111 and elapsed < 3, elapsed
    began = time.perf_counter()
    clock.days(4000)  # everything is due: the heaviest day
    assert len(practice.today().items) == 5
    assert time.perf_counter() - began < 3
