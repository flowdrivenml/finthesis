"""The validated topic rules, and why a paper matched."""

import re
import tomllib
from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from forge.lab.discovery import specializations

from .models import Match, Paper

FILE = Path(__file__).with_name("topics.toml")
MACRO = "rates-and-macro"
TERM = r"^[a-z0-9][a-z0-9 .+-]*\*?$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finance(Strict):
    subjects: list[str]
    topic_sources: list[str] = Field(default_factory=list[str])
    evidence: list[str] = Field(min_length=1)
    one_mention: list[str] = Field(default_factory=list[str])
    title_evidence: list[str] = Field(default_factory=list[str])


class Topic(Strict):
    id: str
    subjects: list[str] = Field(default_factory=list[str])
    terms: list[str] = Field(default_factory=list[str])


class Rules(Strict):
    schema_version: int = Field(ge=1, le=1)
    names: dict[str, str]
    finance: Finance
    topic: list[Topic] = Field(min_length=1)

    @model_validator(mode="after")
    def checked(self) -> "Rules":
        known = {item.id for item in specializations.builtin()} | {MACRO}
        ids = [topic.id for topic in self.topic]
        if unknown := sorted(set(ids) - known):
            raise ValueError(f"Unknown topic: {', '.join(unknown)}")
        if len(ids) != len(set(ids)):
            raise ValueError("A topic is listed twice.")
        terms = [
            *self.finance.evidence,
            *self.finance.title_evidence,
            *(term for topic in self.topic for term in topic.terms),
        ]
        if bad := [term for term in terms if not re.fullmatch(TERM, term)]:
            raise ValueError(f"A term must be lower case words: {bad[0]}")
        return self

    def name(self, identity: str) -> str:
        if identity in self.names:
            return self.names[identity]
        return next(item.name for item in specializations.builtin() if item.id == identity)


@cache
def load(path: Path = FILE) -> Rules:
    return Rules.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


@cache
def _pattern(term: str) -> re.Pattern[str]:
    stem = term.removesuffix("*")
    end = r"\w*" if term.endswith("*") else ""
    # "time series" also finds "time-series", and the other way round.
    words = r"[ -]".join(re.escape(word) for word in re.split(r"[ -]", stem))
    return re.compile(rf"(?<![\w-]){words}{end}(?![\w])", re.IGNORECASE)


def _found(terms: list[str], text: str) -> list[str]:
    """The words actually in the text, one per term."""
    hits: list[str] = []
    for term in terms:
        if match := _pattern(term).search(text):
            word = match.group(0).lower()
            if word not in hits:
                hits.append(word)
    return hits


def _subject(wanted: list[str], paper: Paper) -> str:
    codes = [*paper.subjects, *paper.sources]
    for pattern in wanted:
        for code in codes:
            if code == pattern or (pattern.endswith("*") and code.startswith(pattern[:-1])):
                return code
    return ""


def finance(rules: Rules, paper: Paper) -> str:
    """Why this is finance research, or empty."""
    if code := _subject(rules.finance.subjects, paper):
        if code == "journal-finance":
            return "published in a finance journal"
        return f"listed under {code}"
    if title := _found([*rules.finance.evidence, *rules.finance.title_evidence], paper.title):
        return f"title says “{title[0]}”"
    body = _found(rules.finance.evidence, paper.abstract)
    if len(body) >= 2:
        return f"abstract says “{body[0]}” and “{body[1]}”"
    if body and _subject(rules.finance.one_mention, paper):
        return f"abstract says “{body[0]}”"
    if set(paper.sources) & set(rules.finance.topic_sources) and (found := match(rules, paper)):
        return found[0].reason
    return ""


def match(rules: Rules, paper: Paper) -> list[Match]:
    """Subject codes first, then the title, then the abstract. Strongest first."""
    found: list[Match] = []
    for topic in rules.topic:
        if code := _subject(topic.subjects, paper):
            found.append(Match(topic=topic.id, strength=3, reason=f"listed under {code}"))
        elif title := _found(topic.terms, paper.title):
            found.append(Match(topic=topic.id, strength=2, reason=f"title: “{title[0]}”"))
        else:
            body = _found(topic.terms, paper.abstract)
            # One passing mention in an abstract is not what a paper is about.
            mentions = sum(len(_pattern(t).findall(paper.abstract)) for t in topic.terms)
            if len(body) >= 2 or mentions >= 2:
                words = " and ".join(f"“{word}”" for word in body[:2])
                found.append(Match(topic=topic.id, strength=1, reason=f"abstract: {words}"))
    return sorted(found, key=lambda item: -item.strength)
