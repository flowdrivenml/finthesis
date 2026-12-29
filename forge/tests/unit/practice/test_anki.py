"""Anki: the file that goes out, and a pretend AnkiConnect that reviews come back from."""

import json
import re
import sqlite3
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.practice import anki
from forge.practice.errors import PracticeError
from forge.practice.models import PracticeCardFields
from forge.practice.service import IN_ANKI, Practice

from .conftest import Clock
from .helpers import answer

SPREAD = "markets-spread"
OURS = "note:FinThesis"


def opened(content: bytes, tmp_path: Path) -> dict[str, tuple[str, str, str]]:
    """The notes in a file: id to (guid, front, back)."""
    with zipfile.ZipFile(BytesIO(content)) as file:
        assert set(file.namelist()) == {"collection.anki2", "media"}
        file.extract("collection.anki2", tmp_path)
    db = sqlite3.connect(tmp_path / "collection.anki2")
    try:
        rows = db.execute("SELECT guid, flds FROM notes").fetchall()
        assert db.execute("SELECT COUNT(*) FROM cards").fetchone()[0] == len(rows)
    finally:
        db.close()
    return {f.split("\x1f")[0]: (g, f.split("\x1f")[1], f.split("\x1f")[2]) for g, f in rows}


def test_every_card_can_be_written_for_anki(practice: Practice, tmp_path: Path) -> None:
    every = list(practice.deck.cards.values())
    made = [n for c in every for n in anki.notes(c, "name", c.subject)]
    assert len({n.id for n in made}) == len(made)
    numbers = sum(c.kind == "number" for c in every)
    assert len(made) == len(every) + numbers * (anki.EXAMPLES - 1)
    notes = opened(anki.package(made), tmp_path)
    assert len(notes) == len(made)
    for card in every:
        if card.kind == "number":
            _, front, back = notes[f"{card.id}~1"]
            assert not re.search(r"\{[a-z_]+\}", front + back), card.id
    front = notes["math-argmin"][1]
    assert "\\[\\hat{\\beta}" in front
    for card in every:
        if card.kind == "code":
            letter = re.match(r"<div>([A-H])</div>", notes[card.id][2])
            assert letter, card.id
            listed = re.findall(r"<li>(.*?)</li>", notes[card.id][1], re.DOTALL)
            assert listed["ABCDEFGH".index(letter[1])] in notes[card.id][2]


def test_text_stays_text(practice: Practice, tmp_path: Path) -> None:
    identity = practice.add_card(
        PracticeCardFields(question="Ist <b>ü</b> < 5 & {{x}}?", answer="<script>a()</script>")
    )
    practice.send_to_anki(subjects=[], ideas=[identity], own=False, cards_=[])
    ((_, front, back),) = opened(practice.anki_file(), tmp_path).values()
    assert "&lt;b&gt;ü&lt;/b&gt; &lt; 5 &amp;" in front and "<script>" not in back


def test_a_second_export_has_the_same_ids(practice: Practice, tmp_path: Path) -> None:
    practice.send_to_anki(subjects=["markets"], ideas=[], own=False, cards_=[])
    first = opened(practice.anki_file(), tmp_path / "1")
    again = opened(practice.anki_file(), tmp_path / "2")
    assert {k: v[0] for k, v in first.items()} == {k: v[0] for k, v in again.items()}
    assert practice.send_to_anki(subjects=["markets"], ideas=[], own=False, cards_=[]) == 0


def test_a_card_in_anki_is_asked_only_there(practice: Practice, clock: Clock) -> None:
    practice.send_to_anki(subjects=[], ideas=[], own=False, cards_=[SPREAD])
    with pytest.raises(PracticeError, match=IN_ANKI):
        practice.ask(card=SPREAD)
    with pytest.raises(PracticeError, match=IN_ANKI):
        practice.check(SPREAD, 0, "words")
    assert [c.card for c in practice.anki_cards().cards] == [SPREAD]
    practice.take_back(SPREAD)
    assert practice.ask(card=SPREAD).card == SPREAD
    assert not practice.anki_cards().cards


def test_sending_takes_the_card_out_of_todays_set(practice: Practice) -> None:
    first = practice.today().items[0].card
    practice.send_to_anki(subjects=[], ideas=[], own=False, cards_=[first])
    assert first not in [item.card for item in practice.today().items]
    with pytest.raises(PracticeError, match="Choose"):
        Practice(practice.store.path.parent / "empty").anki_file()


class AnkiConnect:
    def __init__(self) -> None:
        self.notes: dict[int, tuple[str, int]] = {}  # note id: (our field, card id)
        self.reviews: dict[int, list[dict[str, Any]]] = {}
        self.asked: list[str] = []
        self.gone = False

    def add(self, identity: str, *reviews: tuple[str, int], note: int = 0) -> None:
        number = note or len(self.notes) + 1
        self.notes[number] = (identity, number + 100)
        self.reviews[number + 100] = [
            {"id": int(datetime.fromisoformat(at).timestamp() * 1000), "ease": ease, "type": 1}
            for at, ease in reviews
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.gone:
            raise httpx.ConnectError("closed", request=request)
        assert request.url.host == "127.0.0.1" and request.url.port == 8765
        body = json.loads(request.content)
        action, params = body["action"], body["params"]
        self.asked.append(action)
        result: Any = 6
        if action == "findNotes":
            assert params["query"] == '"note:FinThesis*"'
            result = list(self.notes)
        elif action == "notesInfo":
            result = [
                {
                    "noteId": n,
                    "fields": {"ID": {"value": self.notes[n][0]}},
                    "cards": [self.notes[n][1]],
                }
                for n in params["notes"]
            ]
        elif action == "getReviewsOfCards":
            result = {str(c): self.reviews[c] for c in params["cards"]}
        return httpx.Response(200, json={"result": result, "error": None})


def phone(server: AnkiConnect) -> anki.Anki:
    return anki.Anki(transport=httpx.MockTransport(server))


def test_answers_come_back_once_and_reach_the_map(practice: Practice, clock: Clock) -> None:
    practice.send_to_anki(subjects=[], ideas=[], own=False, cards_=[SPREAD])
    server = AnkiConnect()
    server.add(
        SPREAD,
        ("2026-03-02T08:00+01:00", 3),
        ("2026-03-02T08:10+01:00", 1),  # the same day counts once: the first press
        ("2026-03-12T08:00+01:00", 4),
        ("2026-03-25T08:00+01:00", 2),
    )
    clock.days(30)
    assert practice.bring_back(phone(server)).answers == 3
    idea = practice.idea("spread")
    assert idea.state == "known"
    assert [(a.day, a.rating) for a in idea.history] == [
        ("2026-03-25", "hard"),
        ("2026-03-12", "knew"),
        ("2026-03-02", "knew"),
    ]
    assert practice.bring_back(phone(server)).answers == 0
    assert not practice.today().can_undo
    assert set(server.asked) <= {"version", "findNotes", "notesInfo", "getReviewsOfCards"}


def test_only_our_own_cards_are_read(practice: Practice) -> None:
    practice.send_to_anki(subjects=[], ideas=[], own=False, cards_=[SPREAD])
    server = AnkiConnect()
    server.add("someone-elses", ("2026-03-01T08:00+01:00", 3))
    server.add("math-mean", ("2026-03-01T08:00+01:00", 3))  # ours, but never sent
    result = practice.bring_back(phone(server))
    assert (result.answers, result.missing) == (0, 1)
    assert "getReviewsOfCards" not in server.asked


def test_examples_of_one_card_are_one_card(practice: Practice, clock: Clock) -> None:
    practice.send_to_anki(subjects=[], ideas=["basis-point"], own=False, cards_=[])
    server = AnkiConnect()
    server.add("math-bps~1", ("2026-03-01T08:00+01:00", 3))
    server.add("math-bps~2", ("2026-03-01T09:00+01:00", 1))
    assert practice.bring_back(phone(server)).answers == 1
    assert practice.idea("basis-point").history[0].rating == "knew"


def test_without_anki_nothing_changes(practice: Practice) -> None:
    with pytest.raises(PracticeError, match="No card is in Anki"):
        practice.bring_back(phone(AnkiConnect()))
    answer(practice, "math-mean")
    practice.send_to_anki(subjects=[], ideas=[], own=False, cards_=[SPREAD])
    server = AnkiConnect()
    server.gone = True
    before = practice.export()
    with pytest.raises(PracticeError, match="did not answer"):
        practice.bring_back(phone(server))
    assert practice.export() == before


def test_nothing_that_writes_can_be_asked_of_anki() -> None:
    with pytest.raises(AssertionError), httpx.Client() as client:
        anki.Anki()._ask(client, "deleteNotes", notes=[1])  # pyright: ignore[reportPrivateUsage]
