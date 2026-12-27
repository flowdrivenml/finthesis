"""One record for a paper, whichever source it came from."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type Status = Literal["preprint", "working_paper", "published", "unknown"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Link(Strict):
    source: str
    url: str


class Paper(Strict):
    title: str
    authors: list[str] = Field(default_factory=list[str])
    # When the source says the paper appeared. None when it does not say.
    published: date | None = None
    updated: date | None = None
    # Source ids: "arxiv", "nep-mst", "nber".
    sources: list[str]
    doi: str = ""
    arxiv_id: str = ""
    arxiv_version: int = 0
    repec: str = ""
    nber: str = ""
    links: list[Link]
    abstract: str = ""
    subjects: list[str] = Field(default_factory=list[str])
    comments: str = ""
    journal: str = ""
    status: Status = "unknown"
    # None means not counted, never zero.
    citations: int | None = None
    code_links: list[str] = Field(default_factory=list[str])


class Match(Strict):
    # A Discover specialization id, or "rates-and-macro".
    topic: str
    # 3: a subject code, 2: a title term, 1: abstract terms.
    strength: int
    reason: str


class Entry(Strict):
    paper: Paper
    matches: list[Match] = Field(default_factory=list[Match])
    # Why it counts as finance research at all.
    finance: str
