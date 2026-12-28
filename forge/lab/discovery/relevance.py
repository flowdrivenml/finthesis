"""Decide whether a catalogue repository is about trading, and say why.

``trading`` has enough evidence or the reader's own tag. ``tool`` is general technology
without trading evidence. Everything else is ``unrelated``. A strong topic is enough by
itself. So are clear topics and phrases, but blocking terms override those and weak
evidence; they never override a strong topic.
The rules are read from relevance.toml; an optional user file beside categories.toml
replaces individual settings.
"""

from __future__ import annotations

import tomllib
from collections.abc import Collection
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.shared.errors import FinThesisError

from .definitions import MAX_DOCUMENT, Identifier, Subject, Topic, describe, normalize_text

SCHEMA_VERSION = 1
BUILTIN = Path(__file__).with_name("relevance.toml")

Label = Literal["trading", "tool", "unrelated"]


class Concept(BaseModel):
    """One piece of weak evidence, however it is spelled."""

    model_config = ConfigDict(extra="forbid")

    topics: list[Topic] = Field(default_factory=list[str], max_length=40)
    words: list[str] = Field(default_factory=list[str], max_length=40)


class Blocking(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topics: list[Topic] = Field(default_factory=list[str], max_length=200)
    phrases: list[str] = Field(default_factory=list[str], max_length=200)


class Search(BaseModel):
    """Which searches look for trading projects first."""

    model_config = ConfigDict(extra="forbid")

    trading_topics: list[Topic] = Field(max_length=20)
    pages: int = Field(ge=1, le=5)
    pair_with: list[Topic] = Field(max_length=4)
    min_stars: int = Field(ge=0, le=10_000)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    general_categories: list[Identifier] = Field(max_length=300)
    strong_topics: list[Topic] = Field(max_length=400)
    clear_topics: list[Topic] = Field(max_length=400)
    strong_phrases: list[str] = Field(max_length=400)
    weak: dict[str, Concept]
    blocking: Blocking
    search: Search


class Verdict(BaseModel):
    label: Label
    evidence: list[str] = Field(default_factory=list[str])
    blocked: list[str] = Field(default_factory=list[str])


def _phrases(values: Collection[str]) -> list[tuple[str, str]]:
    """``(as written, as searched)``. Scripts without spaces cannot match whole words."""
    result: list[tuple[str, str]] = []
    for value in values:
        normalized = normalize_text(value)
        if not normalized.strip():
            raise FinThesisError("Relevance phrases cannot be empty.")
        result.append((value, normalized if value.isascii() else normalized.strip()))
    return result


class Relevance:
    """Settings compiled for repeated evaluation."""

    def __init__(self, settings: Settings) -> None:
        self.general = frozenset(settings.general_categories)
        self.search = settings.search
        self.strong_topics = frozenset(settings.strong_topics)
        self.clear_topics = frozenset(settings.clear_topics)
        self.strong_phrases = _phrases(settings.strong_phrases)
        self.weak = [
            (name, frozenset(concept.topics), _phrases(concept.words))
            for name, concept in settings.weak.items()
        ]
        self.blocked_topics = frozenset(settings.blocking.topics)
        self.blocked_phrases = _phrases(settings.blocking.phrases)

    def judge(
        self,
        subject: Subject,
        categories: Collection[str],
        *,
        builtin: Collection[str],
        tagged: bool = False,
        named: bool = False,
        hint: str = "",
    ) -> Verdict:
        """``categories`` are the matched ones; ids outside ``builtin`` are the reader's own."""
        if tagged:
            return Verdict(label="trading", evidence=["marked as trading by you"])
        if named:
            return Verdict(label="trading", evidence=["named in a category"])
        strong = [f"topic {topic}" for topic in sorted(subject.topics & self.strong_topics)]
        clear = [f"topic {topic}" for topic in sorted(subject.topics & self.clear_topics)]
        clear += [f"phrase “{said}”" for said, find in self.strong_phrases if find in subject.text]
        weak: list[str] = []
        concepts = 0
        for _, topics, words in self.weak:
            found = [f"topic {topic}" for topic in sorted(subject.topics & topics)]
            found += [f"word “{said}”" for said, find in words if find in subject.text]
            if found:
                concepts += 1
                weak.append(found[0])
        blocked = [f"topic {t}" for t in sorted(subject.topics & self.blocked_topics)]
        blocked += [f"“{said}”" for said, find in self.blocked_phrases if find in subject.text]
        evidence = strong + clear + weak
        if strong:
            label: Label = "trading"
        elif blocked:
            label = "unrelated"
        elif clear or concepts >= 2 or hint:
            label = "trading"
            evidence = evidence or [hint]
        elif any(key in self.general or key not in builtin for key in categories):
            label = "tool"
        else:
            label = "unrelated"
        return Verdict(label=label, evidence=evidence, blocked=blocked)


def parse(text: str, base: Settings | None = None) -> Settings:
    """A complete document, or with ``base`` one that replaces only the settings it names."""
    if len(text.encode()) > MAX_DOCUMENT:
        raise FinThesisError("Relevance rules are limited to 256 KiB.")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FinThesisError(f"Relevance rules are not valid TOML: {exc}") from None
    if document.get("schema_version") != SCHEMA_VERSION:
        raise FinThesisError(f"Relevance rules need schema_version = {SCHEMA_VERSION}.")
    if base:
        document = {**base.model_dump(), **document}
    try:
        return Settings.model_validate(document)
    except ValidationError as exc:
        raise FinThesisError(f"Relevance rules: {describe(exc)}") from None


@lru_cache(maxsize=1)
def builtin() -> Settings:
    return parse(BUILTIN.read_text(encoding="utf-8"))


def fingerprint(folder: Path) -> str:
    """Changes whenever either rules file does."""
    parts: list[str] = []
    for path in (BUILTIN, folder / "relevance.toml"):
        try:
            found = path.stat()
            parts.append(f"{found.st_mtime_ns}:{found.st_size}")
        except OSError:
            parts.append("-")
    return "/".join(parts)


def load(folder: Path) -> tuple[Relevance, str | None]:
    """The built-in rules as they are now, with the optional user file over them."""
    base = parse(BUILTIN.read_text(encoding="utf-8"))
    path = folder / "relevance.toml"
    try:
        return Relevance(parse(path.read_text(encoding="utf-8"), base)), None
    except FileNotFoundError:
        return Relevance(base), None
    except (OSError, UnicodeError, FinThesisError) as exc:
        return Relevance(base), f"{exc} Built-in relevance rules are in use; correct {path}."
