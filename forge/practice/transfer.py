"""Everything out into one readable file, and back in without doubling anything."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .errors import PracticeError
from .models import PracticeIdeaFields, PracticeImported
from .notes import Note, Notes
from .states import Rating

FORMAT = 1


class _Saved(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Idea(_Saved):
    id: str = Field(min_length=1, max_length=80)
    added: str = Field(max_length=10)
    data: dict[str, Any]


class _Answer(_Saved):
    card: str = Field(max_length=80)
    idea: str = Field(max_length=80)
    turn: int = Field(ge=0)
    at: str = Field(max_length=40)
    day: str = Field(max_length=10)
    response: str = Field(max_length=4000)
    correct: int | None = Field(default=None, ge=0, le=1)
    gave_up: int = Field(ge=0, le=1)
    rating: Rating
    undone: bool = False
    via: Literal["", "anki"] = ""


class _Event(_Saved):
    idea: str = Field(max_length=80)
    kind: Literal["claim", "example", "used"]
    text: str = Field(max_length=2000)
    at: str = Field(max_length=40)
    day: str = Field(max_length=10)


class _Merge(_Saved):
    source: str = Field(max_length=80)
    target: str = Field(max_length=80)
    at: str = Field(max_length=40)


class _Note(_Saved):
    id: str = Field(max_length=100)
    text: str = Field(max_length=20_000)
    title: str = Field(default="", max_length=300)
    source: str = Field(default="", max_length=20)
    link: str = Field(default="", max_length=500)
    added: str = Field(default="", max_length=40)
    broken: bool = False


class _File(_Saved):
    finthesis_practice: int
    ideas: list[_Idea] = []
    answers: list[_Answer] = []
    events: list[_Event] = []
    merges: list[_Merge] = []
    notes: list[_Note] = []
    by_hand: list[str] = []
    in_anki: list[str] = []


def _rows(db: sqlite3.Connection, query: str) -> list[dict[str, Any]]:
    cursor = db.execute(query)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def export(db: sqlite3.Connection, notes: Notes) -> str:
    ideas = _rows(db, "SELECT id, added, data FROM idea ORDER BY rowid")
    for idea in ideas:
        idea["data"] = json.loads(idea["data"])
    answers = _rows(
        db,
        "SELECT card, idea, turn, at, day, response, correct, gave_up, rating,"
        " id IN (SELECT answer FROM undone) AS undone, via FROM answer ORDER BY id",
    )
    for answer in answers:
        answer["undone"] = bool(answer["undone"])
    whole = {
        "finthesis_practice": FORMAT,
        "ideas": ideas,
        "answers": answers,
        "events": _rows(db, "SELECT idea, kind, text, at, day FROM event ORDER BY id"),
        "merges": _rows(db, "SELECT source, target, at FROM merge"),
        "notes": [n.__dict__ for n in reversed(notes.all())],
        "by_hand": [day for (day,) in db.execute("SELECT day FROM hand ORDER BY day")],
        "in_anki": [card for (card,) in db.execute("SELECT card FROM anki ORDER BY card")],
    }
    return json.dumps(whole, ensure_ascii=False, indent=2) + "\n"


def read(content: str) -> _File:
    """The whole file is checked before anything of it is saved."""
    try:
        found = _File.model_validate_json(content)
        if found.finthesis_practice > FORMAT:
            raise PracticeError("This file was made by a newer FinThesis. Nothing was taken in.")
        for idea in found.ideas:
            PracticeIdeaFields.model_validate(
                {k: v for k, v in idea.data.items() if k != "removed"}
            )
        for answer in found.answers:
            date.fromisoformat(answer.day)
            datetime.fromisoformat(answer.at)
        for event in found.events:
            date.fromisoformat(event.day)
    except (ValidationError, ValueError) as error:
        raise PracticeError(
            "This is not a Practice file, or it is damaged. Nothing was taken in."
        ) from error
    return found


def take(db: sqlite3.Connection, found: _File) -> PracticeImported:
    """Add what is not here yet. What is here stays as it is."""
    result = PracticeImported()
    here = {
        (data.get("question", ""), data.get("words", ""), data.get("name", "")): identity
        for identity, text in db.execute("SELECT id, data FROM idea")
        for data in [json.loads(text)]
        if identity.startswith("u")
    }
    renamed: dict[str, str] = {}
    for idea in found.ideas:
        data = idea.data
        key = (data.get("question", ""), data.get("words", ""), data.get("name", ""))
        if idea.id.startswith("u") and key in here and here[key] != idea.id:
            renamed[idea.id] = here[key]
            continue
        added = db.execute(
            "INSERT OR IGNORE INTO idea VALUES (?, ?, ?)",
            (idea.id, json.dumps(data, ensure_ascii=False), idea.added),
        ).rowcount
        result.ideas += added

    def card_of(identity: str) -> str:
        own = identity.removeprefix("own-")
        return "own-" + renamed[own] if own != identity and own in renamed else identity

    for answer in found.answers:
        card, idea_id = card_of(answer.card), renamed.get(answer.idea, answer.idea)
        if db.execute("SELECT 1 FROM answer WHERE card=? AND at=?", (card, answer.at)).fetchone():
            continue
        taken = db.execute(
            "SELECT 1 FROM answer WHERE card=? AND turn=?", (card, answer.turn)
        ).fetchone()
        turn = answer.turn
        if taken:
            turn = db.execute("SELECT MAX(turn) + 1 FROM answer WHERE card=?", (card,)).fetchone()[
                0
            ]
        row = db.execute(
            "INSERT INTO answer (card, idea, turn, at, day, response, correct, gave_up, rating, via)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                card,
                idea_id,
                turn,
                answer.at,
                answer.day,
                answer.response,
                answer.correct,
                answer.gave_up,
                answer.rating,
                answer.via,
            ),
        ).lastrowid
        if answer.undone:
            db.execute("INSERT INTO undone VALUES (?, ?)", (row, answer.at))
        result.answers += 1
    for event in found.events:
        idea_id = renamed.get(event.idea, event.idea)
        if not db.execute(
            "SELECT 1 FROM event WHERE idea=? AND kind=? AND at=?", (idea_id, event.kind, event.at)
        ).fetchone():
            db.execute(
                "INSERT INTO event (idea, kind, text, at, day) VALUES (?, ?, ?, ?, ?)",
                (idea_id, event.kind, event.text, event.at, event.day),
            )
    for merge in found.merges:
        source, target = (
            renamed.get(merge.source, merge.source),
            renamed.get(merge.target, merge.target),
        )
        if (
            source != target
            and not db.execute("SELECT 1 FROM merge WHERE source=?", (target,)).fetchone()
        ):
            db.execute("INSERT OR IGNORE INTO merge VALUES (?, ?, ?)", (source, target, merge.at))
    for card in found.in_anki:
        db.execute("INSERT OR IGNORE INTO anki VALUES (?, '')", (card_of(card)[:80],))
    for day in found.by_hand:
        db.execute("INSERT OR IGNORE INTO hand VALUES (?)", (day[:10],))
    # A new set for today, since what is there to ask has changed.
    db.execute("DELETE FROM plan")
    result.answers_total = db.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
    return result


def take_notes(notes: Notes, found: _File, result: PracticeImported) -> None:
    existing = {(n.text, n.link) for n in notes.all()}
    for note in found.notes:
        if note.broken or (note.text.strip(), note.link) in existing:
            continue
        try:
            notes.add(Note(**note.model_dump()))
        except PracticeError:
            continue  # a note of that name is here already, and stays
        result.notes += 1
