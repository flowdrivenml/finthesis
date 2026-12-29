"""Cards are plain files with ids that never change, so a correction keeps progress."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from importlib.resources import files
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .numbers import MAKERS

type Kind = Literal["say", "formula", "number", "code", "mistake", "word"]

SUBJECTS: dict[str, str] = {
    "math": "Math in papers",
    "statistics": "Statistics and probability",
    "code": "Reading code",
    "bugs": "Finding bugs",
    "computers": "How computers work",
    "markets": "Markets",
    "words": "Words",
    "explaining": "Explaining clearly",
}
_ID = r"^[a-z0-9][a-z0-9-]{0,59}$"


class _Plain(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Part(_Plain):
    """One clickable piece of a formula."""

    tex: str = Field(max_length=200)
    say: str = Field(max_length=120)  # for a screen reader
    means: str = Field(max_length=300)


class Card(_Plain):
    id: str = Field(pattern=_ID)
    idea: str = Field(pattern=_ID)
    subject: str
    kind: Kind
    question: str = Field(max_length=300)
    answer: str = Field(max_length=600)
    more: str = Field(default="", max_length=400)  # the usual mistake, or why it matters
    formula: str = Field(default="", max_length=600)
    part: tuple[Part, ...] = ()
    code: str = Field(default="", max_length=800)  # shown, never run
    options: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()
    right: int = -1
    maker: str = ""
    source: str = ""  # a page that was opened and read
    source_name: str = ""

    @model_validator(mode="after")
    def complete(self) -> Card:
        if self.subject not in SUBJECTS:
            raise ValueError(f"{self.id}: unknown subject")
        if self.kind == "number" and self.maker not in MAKERS:
            raise ValueError(f"{self.id}: a number card needs a maker")
        choices = self.options if self.kind == "code" else self.lines
        if self.kind in ("code", "mistake") and not (
            len(choices) > 1 and 0 <= self.right < len(choices)
        ):
            raise ValueError(f"{self.id}: needs choices and the right one")
        if self.kind == "formula" and not (self.formula and self.part):
            raise ValueError(f"{self.id}: a formula card needs a formula and its parts")
        if self.source and not self.source.startswith("https://"):
            raise ValueError(f"{self.id}: a source is an https page")
        return self


class Idea(_Plain):
    id: str = Field(pattern=_ID)
    name: str = Field(max_length=80)
    subject: str
    also: tuple[str, ...] = ()
    first: tuple[str, ...] = ()


class Deck(_Plain):
    ideas: dict[str, Idea]
    cards: dict[str, Card]


@lru_cache(maxsize=1)
def builtin() -> Deck:
    """The shipped cards, in the order the files give them."""
    ideas: dict[str, Idea] = {}
    cards: dict[str, Card] = {}
    folder = files(__package__).joinpath("cards")
    for subject in SUBJECTS:
        data = tomllib.loads(folder.joinpath(f"{subject}.toml").read_text(encoding="utf-8"))
        if data.pop("version", None) != 1:
            raise ValueError(f"{subject}.toml: unknown version")
        for raw in data.pop("idea", []):
            idea = Idea.model_validate({**raw, "subject": subject})
            if idea.id in ideas:
                raise ValueError(f"Idea {idea.id} appears twice")
            ideas[idea.id] = idea
        for raw in data.pop("card", []):
            card = Card.model_validate({**raw, "subject": subject})
            if card.id in cards or card.idea not in ideas:
                raise ValueError(f"Card {card.id} appears twice or has no idea")
            cards[card.id] = card
        if data:
            raise ValueError(f"{subject}.toml: unknown entries {sorted(data)}")
    return Deck(ideas=ideas, cards=cards)
