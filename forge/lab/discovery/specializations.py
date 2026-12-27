"""Specializations: explained, ranked views over the shared discovery categories.

A section names categories and a role. ``core`` defines the specialization,
``supporting`` is used regularly and ``foundation`` is general tooling. A repository
belongs to a specialization when it matches a category of any section. Fit is ordered,
not scored: role first, then where the match was found, then a preferred language and
recent activity. Popularity only breaks ties.
"""

from __future__ import annotations

import tomllib
from collections.abc import Collection, Iterable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from forge.shared.errors import FinThesisError

from .definitions import MAX_DOCUMENT, Color, Icon, Identifier, Label, Subject, describe
from .definitions import normalize_text as normalize

SCHEMA_VERSION = 1
BUILTIN = Path(__file__).with_name("specializations.toml")
MAX_SPECIALIZATIONS = 60

Role = Literal["core", "supporting", "foundation"]
Signal = Literal["topic", "name", "description"]
ROLES: tuple[Role, ...] = ("core", "supporting", "foundation")
SIGNALS: tuple[Signal, ...] = ("topic", "name", "description")


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    role: Role
    categories: list[Identifier] = Field(min_length=1, max_length=12)


class Link(BaseModel):
    """A way to reach categories that are not part of the specialization itself."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=40)
    categories: list[Identifier] = Field(min_length=1, max_length=6)


class Specialization(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Identifier
    name: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=40)
    group: str = Field(min_length=1, max_length=60)
    summary: str = Field(max_length=200)
    icon: Icon = "compass"
    color: Color = "slate"
    languages: list[Label] = Field(default_factory=list[str], max_length=8)
    related: list[Identifier] = Field(default_factory=list[str], max_length=6)
    sections: Annotated[list[Section], Field(min_length=1, max_length=12)]
    links: list[Link] = Field(default_factory=list[Link], max_length=4)

    @model_validator(mode="after")
    def distinct(self) -> Specialization:
        used = self.categories()
        if len(used) != len(set(used)):
            raise ValueError("Use each category in one section only.")
        if all(section.role != "core" for section in self.sections):
            raise ValueError("Add at least one core section.")
        return self

    def categories(self, *roles: Role) -> list[str]:
        return [c for s in self.sections if not roles or s.role in roles for c in s.categories]


class Fit(BaseModel):
    """Why one repository belongs to one specialization, and how it ranks there."""

    specialization: str
    section: str
    role: Role
    category: str
    signal: Signal
    matched: str
    language: bool

    def order(self) -> tuple[int, int, bool]:
        return ROLES.index(self.role), SIGNALS.index(self.signal), not self.language


def _signal(subject: Subject, reasons: Sequence[str]) -> tuple[Signal, str]:
    keywords: list[str] = []
    for reason in reasons:
        kind, _, value = reason.partition(": ")
        if kind.endswith("topic"):
            return "topic", value
        keywords.append(value)
    name = normalize(subject.repository.name)
    for word in keywords:
        if normalize(word) in name:
            return "name", word
    return "description", keywords[0] if keywords else ""


def fit(
    specialization: Specialization, subject: Subject, matches: Mapping[str, Sequence[str]]
) -> Fit | None:
    """The strongest section match, or ``None`` when no category matches."""
    preferred = {value.casefold() for value in specialization.languages}
    found: list[Fit] = []
    for section in specialization.sections:
        for category in section.categories:
            if category not in matches:
                continue
            signal, matched = _signal(subject, matches[category])
            found.append(
                Fit(
                    specialization=specialization.id,
                    section=section.name,
                    role=section.role,
                    category=category,
                    signal=signal,
                    matched=matched,
                    language=subject.language in preferred,
                )
            )
    return min(found, key=Fit.order, default=None)


def best(
    specializations: Iterable[Specialization],
    subject: Subject,
    matches: Mapping[str, Sequence[str]],
) -> Fit | None:
    found = [value for item in specializations if (value := fit(item, subject, matches))]
    return min(found, key=Fit.order, default=None)


def parse(text: str) -> list[Specialization]:
    if len(text.encode()) > MAX_DOCUMENT:
        raise FinThesisError("Specializations are limited to 256 KiB.")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FinThesisError(f"Specializations are not valid TOML: {exc}") from None
    if unknown := set(document) - {"schema_version", "specializations"}:
        raise FinThesisError(f"Unknown specialization setting: {sorted(unknown)[0]}.")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise FinThesisError(f"Specializations need schema_version = {SCHEMA_VERSION}.")
    entries = document.get("specializations", [])
    if not isinstance(entries, list):
        raise FinThesisError("Use [[specializations]] tables.")
    if len(cast(list[object], entries)) > MAX_SPECIALIZATIONS:
        raise FinThesisError(f"Define at most {MAX_SPECIALIZATIONS} specializations.")
    result: dict[str, Specialization] = {}
    for index, entry in enumerate(cast(list[object], entries), start=1):
        value = cast(dict[str, Any], entry) if isinstance(entry, dict) else {}
        label = f"Specialization {index} ({value.get('id', 'no id')})"
        try:
            item = Specialization.model_validate(value)
        except ValidationError as exc:
            raise FinThesisError(f"{label}: {describe(exc)}") from None
        if item.id in result:
            raise FinThesisError(f"{label}: this identifier appears twice.")
        result[item.id] = item
    return list(result.values())


@lru_cache(maxsize=1)
def builtin() -> tuple[Specialization, ...]:
    return tuple(parse(BUILTIN.read_text(encoding="utf-8")))


def load(folder: Path) -> tuple[list[Specialization], str | None]:
    """Built-ins plus the optional user file, which replaces or adds by identifier."""
    merged = {item.id: item for item in builtin()}
    path = folder / "specializations.toml"
    try:
        user = parse(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        user = []
    except (OSError, UnicodeError, FinThesisError) as exc:
        return list(merged.values()), f"{exc} Built-in specializations are in use; correct {path}."
    merged.update({item.id: item for item in user})
    return list(merged.values()), None


def active_categories(
    specializations: Iterable[Specialization], following: Collection[str]
) -> set[str]:
    return {c for item in specializations if item.id in following for c in item.categories()}
