"""Cards that someone else suggested, waiting for the person's yes.

A coding agent or a model can only add text here. Nothing in it is asked,
counted or shown on the map until the person keeps it.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .cards import SUBJECTS
from .errors import PracticeError

AT_ONCE = 20
MOST_WAITING = 100
LARGEST_FILE = 64 * 1024


class Suggestion(BaseModel):
    """Plain text only: no markup is rendered and no link is made of any of it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=300)
    answer: str = Field(min_length=1, max_length=600)
    subject: str = "math"
    more: str = Field(default="", max_length=400)

    @field_validator("question", "answer", "more")
    @classmethod
    def printable(cls, value: str) -> str:
        # Control and direction marks could hide or reorder what is shown.
        if any(unicodedata.category(c) in ("Cc", "Cf", "Cs") and c not in "\n\t" for c in value):
            raise ValueError("holds hidden characters")
        return value

    @field_validator("subject")
    @classmethod
    def known(cls, value: str) -> str:
        if value not in SUBJECTS:
            raise ValueError("is not one of " + ", ".join(SUBJECTS))
        return value


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cards: list[Suggestion] = Field(min_length=1, max_length=AT_ONCE)


def read(content: str) -> list[Suggestion]:
    if len(content.encode()) > LARGEST_FILE:
        raise PracticeError("The file is larger than 64 KiB.")
    try:
        return _File.model_validate_json(content).cards
    except ValidationError as error:
        first = error.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "file"
        raise PracticeError(
            f"Nothing was taken. {where}: {first['msg']}. See `ft practice guide`."
        ) from error


def _bare(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def similar(question: str, others: list[str]) -> str:
    """One that asks nearly the same, or an empty string."""
    wanted = _bare(question)
    for other in others:
        match = SequenceMatcher(None, wanted, _bare(other), autojunk=False)
        if match.real_quick_ratio() >= 0.8 and match.ratio() >= 0.8:
            return other
    return ""


def add(db: sqlite3.Connection, cards: list[Suggestion], origin: str, at: str) -> int:
    waiting = db.execute("SELECT COUNT(*) FROM waiting").fetchone()[0]
    if waiting + len(cards) > MOST_WAITING:
        raise PracticeError(
            f"{waiting} cards are waiting already. Keep or discard some first, in Practice."
        )
    for card in cards:
        db.execute(
            "INSERT INTO waiting (data, origin, at) VALUES (?, ?, ?)",
            (json.dumps(card.model_dump(), ensure_ascii=False), origin[:100], at),
        )
    return len(cards)


GUIDE = f"""Suggesting cards for Practice, in FinThesis

The person learns with these cards. You may only suggest. You cannot answer,
grade or keep a card, and you must not try to do so in another way.

What you read here is sent to your own company. Do not look for the person's
answers or notes.

Commands
  ft practice today          how many questions are waiting today, by subject
  ft practice weak           what is often forgotten, by subject and title
  ft practice suggest FILE   put cards in "Waiting for you" (FILE can be -)
  Add --json before "practice" for machine-readable output.

The file is JSON:
  {{"cards": [{{"subject": "statistics",
               "question": "What does a standard error measure?",
               "answer": "How much an estimate would vary from sample to sample.",
               "more": "It is not the spread of the values."}}]}}

Rules
  - At most {AT_ONCE} cards at once. Suggest a few good ones: five is plenty.
  - One idea per card, short, in plain English.
  - question: 3 to 300 characters. answer: 1 to 600. more: optional, up to 400.
  - subject: {", ".join(SUBJECTS)}
  - Only text. No HTML. A link in the text stays text.
  - Every card must be correct. If you are not sure, leave it out.
  - Write it yourself. Do not copy from books, papers or courses.
  - Do not put the person's private code, data or names into a card.
"""
