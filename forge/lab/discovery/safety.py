"""Which repositories are trading bots, and what to be careful about.

Signs are cautions read from public text. Nothing here calls a repository safe,
verified or a scam, and nothing is ever downloaded, cloned or run.
"""

from __future__ import annotations

import html
import re
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from .definitions import normalize_text
from .models import Repository

BUILTIN = Path(__file__).with_name("safety.toml")


class SignRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    patterns: list[str]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bot_categories: list[str]
    always_bot_categories: list[str]
    bot_words: list[str]
    clone_words: list[str]
    clone_categories: list[str]
    young_days: int
    young_stars: int
    identical_length: int
    sign: list[SignRule]


class Sign(BaseModel):
    sign: str
    evidence: str


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings.model_validate(tomllib.loads(BUILTIN.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _patterns() -> list[tuple[str, list[re.Pattern[str]]]]:
    return [(s.name, [re.compile(p, re.IGNORECASE) for p in s.patterns]) for s in settings().sign]


def _words(repository: Repository) -> str:
    return normalize_text(
        f"{repository.name} . {repository.description or ''} . {' '.join(repository.topics)}"
    )


def is_bot(repository: Repository, categories: Iterable[str]) -> bool:
    rules = settings()
    if set(rules.always_bot_categories) & set(categories):
        return True
    text = _words(repository)
    return any(f" {word} " in text for word in rules.bot_words)


def is_clone(repository: Repository, categories: Iterable[str]) -> bool:
    rules = settings()
    if not set(rules.clone_categories) & set(categories):
        return False
    text = _words(repository)
    return any(normalize_text(word) in text for word in rules.clone_words)


def plain(document: str) -> str:
    """Readable text from a stored README."""
    return " ".join(html.unescape(re.sub(r"<[^>]{0,2000}>", " ", document)).split())


def _quote(text: str, start: int, end: int) -> str:
    return "…" + text[max(0, start - 50) : end + 50].strip() + "…"


def signs(repository: Repository, readme: str = "", now: datetime | None = None) -> list[Sign]:
    """Cautions from this repository's own text and age."""
    found: list[Sign] = []
    description = repository.description or ""
    for name, patterns in _patterns():
        for where, text in (("Description", description), ("README", readme)):
            match = next((m for p in patterns if (m := p.search(text))), None)
            if match:
                quote = _quote(text, match.start(), match.end())
                found.append(Sign(sign=name, evidence=f"{where}: “{quote}”"))
                break
    rules = settings()
    if repository.created_at:
        try:
            created = datetime.fromisoformat(repository.created_at.replace("Z", "+00:00"))
        except ValueError:
            return found
        age = ((now or datetime.now(UTC)) - created).days
        if 0 <= age < rules.young_days and repository.stars >= rules.young_stars:
            found.append(
                Sign(
                    sign="Very new repository with many stars",
                    evidence=f"{repository.stars} stars, created {age} days ago.",
                )
            )
    return found


def identical(repositories: Iterable[Repository]) -> Mapping[int, Sign]:
    """Different owners publishing the same description."""
    groups: defaultdict[str, list[Repository]] = defaultdict(list)
    for item in repositories:
        text = normalize_text(item.description or "")
        if len(text) >= settings().identical_length:
            groups[text].append(item)
    result: dict[int, Sign] = {}
    for items in groups.values():
        if len({i.owner.casefold() for i in items}) < 2:
            continue
        for item in items:
            others = [i.full_name for i in items if i.id != item.id][:3]
            result[item.id] = Sign(
                sign="Near-identical repositories",
                evidence="The same description as " + ", ".join(others) + ".",
            )
    return result
