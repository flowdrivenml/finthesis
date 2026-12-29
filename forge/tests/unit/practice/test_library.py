"""Own cards, notes, add to study, explain, the paper line, and moving out and in."""

import json
import sqlite3
from pathlib import Path

import pytest

from forge.practice.errors import PracticeError
from forge.practice.models import (
    PracticeCardFields,
    PracticeIdeaFields,
    PracticeNoteFields,
    PracticeStudy,
)
from forge.practice.service import Practice

from .conftest import Clock
from .helpers import answer


def card(practice: Practice, question: str = "What is a rebate?", text: str = "Money back.") -> str:
    return practice.add_card(PracticeCardFields(question=question, answer=text, subject="markets"))


def test_a_new_card_needs_only_a_question_and_is_asked_from_tomorrow(
    practice: Practice, clock: Clock
) -> None:
    identity = practice.add_card(PracticeCardFields(question="What is a rebate?"))
    (mine,) = practice.mine().cards
    assert (mine.id, mine.name, mine.state, mine.paused) == (
        identity,
        "What is a rebate?",
        "met",
        False,
    )
    assert all(item.card != mine.card for item in practice.today().items)
    clock.days(1)
    assert any(item.card == mine.card for item in practice.today().items)


def test_a_paused_card_is_not_asked_and_keeps_its_history(practice: Practice, clock: Clock) -> None:
    identity = card(practice)
    answer(practice, "own-" + identity, "knew")
    clock.days(400)
    practice.edit(identity, _fields(paused=True))
    assert all(item.idea != identity for item in practice.today().items)
    assert practice.mine().cards[0].paused
    practice.edit(identity, _fields(paused=False))
    clock.days(1)
    assert any(item.idea == identity for item in practice.today().items)
    assert len(practice.idea(identity).history) == 1


def _fields(**values: object) -> PracticeIdeaFields:
    return PracticeIdeaFields.model_validate(values)


def test_edit_and_remove_an_own_card(practice: Practice) -> None:
    identity = card(practice)
    practice.edit(
        identity, _fields(question="What is a maker rebate?", words="Paid to add orders.")
    )
    (mine,) = practice.mine().cards
    assert (mine.question, mine.answer) == ("What is a maker rebate?", "Paid to add orders.")
    practice.remove(identity)
    assert not practice.mine().cards


def test_add_to_study_is_met_and_keeps_only_the_piece(practice: Practice) -> None:
    made = practice.study(
        PracticeStudy(
            text="adverse selection",
            question="What does “adverse selection” mean?",
            met_kind="paper",
            met="A paper about market making",
            link="https://arxiv.org/abs/0000.00000",
        )
    )
    idea = practice.idea(made.id)
    assert (made.existing, idea.state, idea.met_kind, idea.history) == (False, "met", "paper", [])
    assert idea.question == "What does “adverse selection” mean?"
    again = practice.study(PracticeStudy(text="Adverse Selection"))
    assert (again.id, again.existing) == (made.id, True)


def test_adding_a_known_name_uses_the_idea_that_is_there(practice: Practice) -> None:
    made = practice.study(PracticeStudy(text="p-value", met_kind="paper", link="https://x.test/a"))
    assert (made.id, made.existing) == ("p-value", True)
    idea = practice.idea("p-value")
    assert (idea.state, idea.link) == ("met", "https://x.test/a")


def test_a_pasted_formula_becomes_a_formula_card(practice: Practice, clock: Clock) -> None:
    text = r"$\hat{y}_t = \alpha y_{t-1}$"
    made = practice.study(PracticeStudy(text=text, words="Yesterday, scaled."))
    mine = practice.mine().cards[0]
    assert mine.formula == r"\hat{y}_t = \alpha y_{t-1}"
    assert practice.ask(idea=made.id).formula == mine.formula
    plain = practice.study(PracticeStudy(text="a cost of 5 bps"))
    assert practice.idea(plain.id).question == ""
    assert not next(c for c in practice.mine().cards if c.id == plain.id).formula


def test_explain_reads_the_cards_and_changes_nothing(practice: Practice) -> None:
    found = practice.explain("We report the p-value of each test.").found
    assert [f.idea for f in found] == ["p-value"]
    assert found[0].answer and found[0].state == "met"
    assert practice.ideas().total == 0
    assert practice.explain("nothing here is on any card zzz").found == []
    shown = practice.explain(r"\bar{x} = \frac{1}{n}\sum_{i=1}^{n} x_i").found
    assert shown[0].idea == "mean-bar"


@pytest.mark.parametrize(
    "text, ideas",
    [
        ("The standard errors differ.", []),  # not the exact name
        ("Each standard error is shown.", ["standard-error"]),
        ("We used an SE of two.", ["standard-error"]),
        ("se is a word in another language", []),
        ("A spreadsheet.", []),
        ("The spread widened.", ["spread"]),
    ],
)
def test_only_exact_names_are_found(practice: Practice, text: str, ideas: list[str]) -> None:
    assert [f.idea for f in practice.explain(text).found] == ideas


def test_the_paper_line_counts_only_the_map_and_can_be_turned_off(
    practice: Practice, clock: Clock
) -> None:
    text = "The spread and the p-value and the funding rate."
    assert practice.mentions(text).found == 0
    assert not practice.store.exists(), "reading a paper starts no file"
    answer(practice, "markets-spread", "knew")
    practice.study(PracticeStudy(text="p-value"))
    line = practice.mentions(text)
    assert (line.found, line.known, line.fading) == (2, 0, 0)
    practice.paper_line(False)
    assert practice.mentions(text).found == 0
    assert not practice.mine().paper_line


def test_notes_are_markdown_files_and_never_asked(practice: Practice, clock: Clock) -> None:
    identity = practice.add_note(
        PracticeNoteFields(
            text="Fees matter more than the signal. Über alles: ü.",
            title="A paper",
            source="paper",
            link="https://x.test/p",
        )
    )
    path = Path(practice.notes().folder) / f"{identity}.md"
    assert path.read_text(encoding="utf-8").startswith("---\nversion: 1\ntitle: A paper\n")
    (note,) = practice.notes("fees").notes
    assert (note.source, note.link, note.broken) == ("paper", "https://x.test/p", False)
    assert not practice.notes("absent").notes
    clock.days(3)
    assert all("Fees" not in item.name for item in practice.today().items)
    assert practice.ideas().total == 0
    practice.edit_note(identity, "Shorter.")
    assert practice.notes().notes[0].text == "Shorter."
    practice.remove_note(identity)
    assert not practice.notes().notes
    assert path.with_suffix(".removed").exists(), "nothing is thrown away"


def test_a_note_file_of_another_form_is_shown_and_left_alone(practice: Practice) -> None:
    folder = Path(practice.notes().folder)
    folder.mkdir(parents=True)
    (folder / "mine.md").write_text("# Just my own file\n")
    (note,) = practice.notes().notes
    assert note.broken and note.text == "# Just my own file\n"
    with pytest.raises(PracticeError, match="not changed"):
        practice.edit_note("mine", "other")
    assert (folder / "mine.md").read_text() == "# Just my own file\n"
    for name in ("../mine", ".hidden", "a/b"):
        with pytest.raises(PracticeError):
            practice.edit_note(name, "x")


def test_a_note_that_cannot_be_saved_leaves_the_old_one(
    practice: Practice, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity = practice.add_note(PracticeNoteFields(text="First."))

    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.replace", full)
    with pytest.raises(PracticeError, match="not saved"):
        practice.edit_note(identity, "Second.")
    assert practice.notes().notes[0].text == "First."
    assert len(list(Path(practice.notes().folder).iterdir())) == 1


def _other(tmp_path: Path, clock: Clock) -> Practice:
    return Practice(tmp_path / "elsewhere", clock=clock)


def _busy(practice: Practice, clock: Clock) -> str:
    identity = card(practice)
    answer(practice, "own-" + identity, "knew")
    answer(practice, "markets-spread", "knew")
    practice.undo()
    practice.use(identity, "example", "My own example.")
    practice.claim("p-value")
    practice.add_note(PracticeNoteFields(text="A note.", link="https://x.test/n"))
    practice.hand(True)
    return identity


def test_everything_moves_out_and_in_and_nothing_is_doubled(
    practice: Practice, clock: Clock, tmp_path: Path
) -> None:
    identity = _busy(practice, clock)
    content = practice.export()
    assert json.loads(content)["finthesis_practice"] == 1 and "A note." in content
    other = _other(tmp_path, clock)
    first = other.take_in(content)
    assert (first.ideas, first.answers, first.notes) == (1, 2, 1)
    assert other.idea(identity) == practice.idea(identity)
    assert other.idea("spread").history == []
    again = other.take_in(content)
    assert (again.ideas, again.answers, again.notes) == (0, 0, 0)
    assert len(other.mine().cards) == 1 and len(other.notes().notes) == 1


def test_the_same_card_made_on_two_computers_is_one(
    practice: Practice, clock: Clock, tmp_path: Path
) -> None:
    identity = card(practice)
    answer(practice, "own-" + identity, "knew")
    other = _other(tmp_path, clock)
    theirs = card(other)
    clock.days(1)
    answer(other, "own-" + theirs, "forgot")
    other.take_in(practice.export())
    (mine,) = other.mine().cards
    assert mine.id == theirs
    assert len(other.idea(theirs).history) == 2


def test_taking_in_cards_and_notes_makes_nothing_known(
    practice: Practice, clock: Clock, tmp_path: Path
) -> None:
    card(practice)
    practice.study(PracticeStudy(text="adverse selection"))
    practice.add_note(PracticeNoteFields(text="A note."))
    other = _other(tmp_path, clock)
    other.take_in(practice.export())
    assert {row.state for row in other.ideas().ideas} == {"met"}


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "{}",
        '{"finthesis_practice": 2}',
        '{"finthesis_practice": 1, "ideas": [{"id": "u1", "added": "", "data": {"x": 1}}]}',
        '{"finthesis_practice": 1, "answers": [{"card": "a"}]}',
    ],
)
def test_a_damaged_file_takes_nothing_in(practice: Practice, content: str) -> None:
    card(practice)
    before = practice.export()
    with pytest.raises(PracticeError, match="Nothing was taken in"):
        practice.take_in(content)
    assert practice.export() == before


def test_a_file_from_stage_one_gains_the_new_column(practice: Practice, clock: Clock) -> None:
    answer(practice, "markets-spread", "knew")
    with sqlite3.connect(practice.store.path) as db:
        db.execute("ALTER TABLE answer DROP COLUMN via")
        db.execute("DROP TABLE waiting")
        db.execute("DROP TABLE anki")
        db.execute("PRAGMA user_version = 1")
    fresh = Practice(practice.store.path.parent, clock=clock)
    assert len(fresh.idea("spread").history) == 1
    assert '"via": ""' in fresh.export()
