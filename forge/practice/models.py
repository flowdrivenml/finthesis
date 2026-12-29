"""What Practice shows. Plain data, with no page and no server in it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .cards import Kind, Part
from .states import Rating, Reason, State

type MetKind = Literal["", "paper", "article", "page", "notebook", "card set", "agent"]


class PracticeChoice(BaseModel):
    rating: Rating
    days: int
    date: str


class PracticeReveal(BaseModel):
    response: str
    gave_up: bool
    correct: bool | None  # None: the person compares and judges
    answer: str
    more: str = ""
    right: int = -1
    source: str = ""
    source_name: str = ""
    choices: list[PracticeChoice]


class PracticeQuestion(BaseModel):
    card: str
    turn: int
    idea: str
    name: str
    subject: str
    kind: Kind
    # Empty for the person's own idea without a question of its own.
    question: str
    formula: str = ""
    parts: list[Part] = []
    code: str = ""
    options: list[str] = []
    lines: list[str] = []
    unit: str = ""
    reverse: bool = False  # a word card asked from its meaning
    new: bool
    reveal: PracticeReveal | None = None


class PracticeItem(BaseModel):
    card: str
    idea: str
    name: str
    kind: Kind
    done: bool
    rating: Rating | None = None
    days: int = 0  # until it returns


class PracticeHand(BaseModel):
    task: str
    done: bool


class PracticeToday(BaseModel):
    day: str
    items: list[PracticeItem]
    question: PracticeQuestion | None
    hand: PracticeHand
    can_undo: bool


class PracticeWhy(BaseModel):
    reason: Reason
    times: int
    span_days: int
    ago_days: int


class PracticeRow(BaseModel):
    id: str
    name: str
    subject: str
    state: State


class PracticeIdeas(BaseModel):
    ideas: list[PracticeRow]
    total: int  # that match, though only a page of them is sent
    counts: dict[str, int]  # by state, before the state filter


class PracticeUse(BaseModel):
    kind: Literal["example", "used"]
    text: str
    day: str


class PracticeAnswer(BaseModel):
    day: str
    rating: Rating


class PracticeIdea(PracticeRow):
    why: PracticeWhy
    builtin: bool
    also: list[str]
    words: str
    met_kind: MetKind
    met: str
    link: str
    question: str
    first: list[PracticeRow]
    merged: list[PracticeRow]
    uses: list[PracticeUse]
    history: list[PracticeAnswer]
    claimed: bool  # said to be known, and not asked since
    cards: int
    in_anki: int = 0


class PracticeIdeaFields(BaseModel):
    """What the person writes about an idea. A missing field stays as it was."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    subject: str | None = None
    also: list[str] | None = Field(default=None, max_length=10)
    words: str | None = Field(default=None, max_length=2000)
    met_kind: MetKind | None = None
    met: str | None = Field(default=None, max_length=200)
    link: str | None = Field(default=None, max_length=500, pattern=r"^(https?://\S*)?$")
    question: str | None = Field(default=None, max_length=300)
    first: list[str] | None = Field(default=None, max_length=10)
    # The short piece the person chose, never a whole article, and a formula among it.
    piece: str | None = Field(default=None, max_length=1000)
    formula: str | None = Field(default=None, max_length=600)
    paused: bool | None = None


class PracticeSubjectCard(BaseModel):
    card: str
    name: str
    kind: Kind
    question: str


class PracticeSubject(BaseModel):
    id: str
    name: str
    on: bool
    known: int
    shaky: int  # learning or fading
    new: int
    cards: list[PracticeSubjectCard]


class PracticeSubjects(BaseModel):
    subjects: list[PracticeSubject]
    badge: bool  # the quiet number in the sidebar


class PracticeWaiting(BaseModel):
    waiting: int


class PracticeMine(BaseModel):
    """A card of the person's own."""

    id: str  # of its idea
    card: str
    name: str
    question: str
    answer: str
    formula: str
    link: str
    subject: str
    state: State
    paused: bool
    in_anki: bool = False


class PracticeMyCards(BaseModel):
    cards: list[PracticeMine]
    paper_line: bool


class PracticeCardFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(default="", max_length=2000)
    link: str = Field(default="", max_length=500, pattern=r"^(https?://\S*)?$")
    subject: str = "math"


class PracticeStudy(BaseModel):
    """What the person selected and chose to learn."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=1000)
    question: str = Field(default="", max_length=300)
    words: str = Field(default="", max_length=2000)
    subject: str = "math"
    met_kind: MetKind = ""
    met: str = Field(default="", max_length=200)
    link: str = Field(default="", max_length=500, pattern=r"^(https?://\S*)?$")


class PracticeStudied(BaseModel):
    id: str
    name: str
    existing: bool  # it was on the list of ideas already


class PracticeFound(BaseModel):
    idea: str
    name: str
    state: State
    answer: str
    more: str
    formula: str


class PracticeExplained(BaseModel):
    found: list[PracticeFound]


class PracticeMentions(BaseModel):
    found: int
    known: int
    fading: int


class PracticeNote(BaseModel):
    id: str
    title: str
    source: str
    link: str
    added: str
    text: str
    broken: bool


class PracticeNotes(BaseModel):
    notes: list[PracticeNote]
    folder: str


class PracticeNoteFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    title: str = Field(default="", max_length=200)
    source: Literal["", "paper", "article", "page"] = ""
    link: str = Field(default="", max_length=500, pattern=r"^(https?://\S*)?$")


class PracticeImported(BaseModel):
    ideas: int = 0
    answers: int = 0
    notes: int = 0
    answers_total: int = 0


class PracticeSuggested(BaseModel):
    """A card someone else suggested, waiting for the person's yes."""

    id: int
    origin: str
    question: str
    answer: str
    more: str
    subject: str
    similar: str  # a question that asks nearly the same, if there is one


class PracticeInbox(BaseModel):
    cards: list[PracticeSuggested]


class PracticeHelperChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["", "ollama", "other"] = ""
    port: int = Field(default=11434, ge=1, le=65535)
    model: str = Field(default="", max_length=200)
    address: str = Field(default="", max_length=300)
    other_model: str = Field(default="", max_length=200)
    suggest: bool = False
    explain: bool = False
    comment: bool = False
    byhand: bool = False


class PracticeHelpers(PracticeHelperChoice):
    model_config = ConfigDict(extra="ignore")
    company: str = ""
    agreed: bool = False
    has_key: bool = False
    keeps_keys: bool = True


class PracticeModel(BaseModel):
    name: str
    size: int


class PracticeModels(BaseModel):
    models: list[PracticeModel]
    left_out: int  # they run on Ollama's servers


class PracticeHelp(BaseModel):
    who: str
    text: str = ""
    right: str = ""
    missing: str = ""
    added: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class PracticeAnki(BaseModel):
    cards: list[PracticeSubjectCard]  # asked in Anki now


class PracticeSend(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subjects: list[str] = Field(default_factory=list[str], max_length=20)
    ideas: list[str] = Field(default_factory=list[str], max_length=100)
    cards: list[str] = Field(default_factory=list[str], max_length=100)
    own: bool = False


class PracticeBroughtBack(BaseModel):
    answers: int
    missing: int  # sent, but not in Anki
