"""Declarative discovery categories: validation, matching and user customization.

Matching semantics, applied to every repository in the local catalogue:

* Positive signals are ``topics_any`` and ``keywords_any``. When either is given,
  at least one listed topic *or* keyword must match.
* ``topics_all`` additionally requires every listed topic.
* ``context_topics`` additionally requires at least one of its topics. It narrows
  a broad signal such as ``tutorial`` to a research context.
* ``repositories`` names exact ``owner/name`` repositories that always belong,
  whatever the other rules say. The reader's removal and safety checks still apply.
* ``excluded_topics`` and ``excluded_keywords`` take precedence over any match.
* Keywords are matched on whole words in the repository name and description,
  ignoring case and treating ``-``, ``_`` and ``/`` as spaces.
* ``on_demand`` leaves a category out of ordinary refreshes until a followed
  specialization uses it. Stored repositories are still matched against it.
* ``languages``, ``licenses``, ``min_stars``, ``created_after``,
  ``pushed_within_days``, ``include_forks`` and ``include_archived`` apply
  independently. An empty value restricts nothing. When a restriction is set and
  the repository value is unknown, the repository does not match.

Definitions are data only. Nothing in them is evaluated or executed.
"""

from __future__ import annotations

import hashlib
import os
import re
import tomllib
import unicodedata
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal, cast

import tomlkit
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from forge.shared.errors import FinThesisError

from .models import Repository

SCHEMA_VERSION = 1
BUILTIN = Path(__file__).with_name("categories.toml")
MAX_DOCUMENT = 256 * 1024
MAX_CATEGORIES = 200
# The reason stored for a repository a category names.
NAMED = "named in this category"

Identifier = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
Topic = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,49}$")]
Keyword = Annotated[str, Field(min_length=2, max_length=60)]
Label = Annotated[str, Field(min_length=1, max_length=40)]
FullName = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$")]
Color = Literal["gold", "emerald", "cyan", "violet", "coral", "blue", "orange", "slate"]
Icon = Literal[
    "activity",
    "archive",
    "banknote",
    "bar-chart",
    "book-open",
    "brain",
    "calculator",
    "chart-line",
    "columns",
    "compass",
    "cpu",
    "database",
    "flask",
    "gauge",
    "git-branch",
    "graduation-cap",
    "layers",
    "library",
    "network",
    "notebook",
    "radar",
    "scale",
    "search",
    "shield",
    "sigma",
    "sliders",
    "table",
    "target",
    "timer",
    "trending-up",
    "waves",
    "zap",
]


class Category(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Identifier
    name: str = Field(min_length=1, max_length=80)
    group: str = Field(default="Custom", min_length=1, max_length=60)
    description: str = Field(default="", max_length=400)
    icon: Icon = "compass"
    color: Color = "slate"
    enabled: bool = True
    on_demand: bool = False
    revision: int = Field(default=1, ge=1)

    topics_any: list[Topic] = Field(default_factory=list[str], max_length=40)
    topics_all: list[Topic] = Field(default_factory=list[str], max_length=20)
    context_topics: list[Topic] = Field(default_factory=list[str], max_length=20)
    keywords_any: list[Keyword] = Field(default_factory=list[str], max_length=40)
    excluded_topics: list[Topic] = Field(default_factory=list[str], max_length=40)
    excluded_keywords: list[Keyword] = Field(default_factory=list[str], max_length=40)

    repositories: list[FullName] = Field(default_factory=list[str], max_length=40)
    # Topics or keywords that by themselves show a trading project.
    shows_trading: list[Keyword] = Field(default_factory=list[str], max_length=40)

    languages: list[Label] = Field(default_factory=list[str], max_length=20)
    licenses: list[Label] = Field(default_factory=list[str], max_length=20)
    min_stars: int = Field(default=0, ge=0, le=10_000_000)
    created_after: date | None = None
    pushed_within_days: int | None = Field(default=None, ge=1, le=3650)
    include_forks: bool = False
    include_archived: bool = False

    default_sort: Literal["stars", "forks", "updated", "created", "name"] = "stars"
    search_pages: int = Field(default=1, ge=1, le=5, description="Pages of 100 per GitHub query")

    @model_validator(mode="after")
    def restricts(self) -> Category:
        if not (self.topics_any or self.topics_all or self.keywords_any):
            raise ValueError("Add at least one topic or keyword; otherwise everything matches.")
        return self


class CategoryView(Category):
    origin: Literal["builtin", "custom", "override"] = "builtin"
    builtin_updated: bool = False


class Problems(BaseModel):
    message: str | None = None


_SEPARATORS = re.compile(r"[\W_]+", re.UNICODE)


def normalize_text(value: str) -> str:
    """Lowercase words separated by single spaces, padded for whole-word matching."""
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " " + " ".join(_SEPARATORS.sub(" ", folded).split()) + " "


class Subject:
    """Precomputed matching inputs for one repository."""

    def __init__(self, repository: Repository) -> None:
        self.repository = repository
        self.topics = frozenset(repository.topics)
        self.text = normalize_text(f"{repository.name} . {repository.description or ''}")
        self.language = (repository.language or "").casefold()
        self.license = (repository.license or "").casefold()


def _moment(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class Rule:
    """A category compiled for repeated evaluation."""

    def __init__(self, category: Category, *, now: datetime | None = None) -> None:
        self.category = category
        self.now = now or datetime.now(UTC)
        self.keywords = [(word, normalize_text(word)) for word in category.keywords_any]
        self.excluded = [normalize_text(word) for word in category.excluded_keywords]
        self.languages = {value.casefold() for value in category.languages}
        self.licenses = {value.casefold() for value in category.licenses}
        self.named = {value.casefold() for value in category.repositories}

    def evaluate(self, subject: Subject) -> list[str] | None:
        """The reasons a repository matched, or ``None`` when it does not."""
        rule, repository = self.category, subject.repository
        if repository.full_name.casefold() in self.named:
            return [NAMED]
        if subject.topics.intersection(rule.excluded_topics):
            return None
        if any(word in subject.text for word in self.excluded):
            return None
        if not set(rule.topics_all) <= subject.topics:
            return None
        if rule.context_topics and not subject.topics.intersection(rule.context_topics):
            return None
        reasons = [f"topic: {topic}" for topic in rule.topics_any if topic in subject.topics]
        reasons += [f"keyword: {word}" for word, form in self.keywords if form in subject.text]
        if (rule.topics_any or rule.keywords_any) and not reasons:
            return None
        reasons = [f"required topic: {topic}" for topic in rule.topics_all] + reasons
        if repository.fork and not rule.include_forks:
            return None
        if repository.archived and not rule.include_archived:
            return None
        if repository.stars < rule.min_stars:
            return None
        if self.languages and subject.language not in self.languages:
            return None
        if self.licenses and subject.license not in self.licenses:
            return None
        if rule.created_after:
            created = _moment(repository.created_at)
            if created is None or created.date() < rule.created_after:
                return None
        if rule.pushed_within_days:
            pushed = _moment(repository.pushed_at)
            if pushed is None or self.now - pushed > timedelta(days=rule.pushed_within_days):
                return None
        return reasons


def parse(text: str) -> tuple[list[Category], list[str]]:
    """Validate a TOML document. Returns categories and disabled identifiers."""
    if len(text.encode()) > MAX_DOCUMENT:
        raise FinThesisError("Discovery rules are limited to 256 KiB.")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FinThesisError(f"Discovery rules are not valid TOML: {exc}") from None
    unknown = set(document) - {"schema_version", "disabled", "categories"}
    if unknown:
        raise FinThesisError(f"Unknown discovery setting: {sorted(unknown)[0]}.")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise FinThesisError(f"Discovery rules need schema_version = {SCHEMA_VERSION}.")
    entries = document.get("categories", [])
    disabled = document.get("disabled", [])
    if not isinstance(entries, list) or not isinstance(disabled, list):
        raise FinThesisError("Use [[categories]] tables and a list of disabled identifiers.")
    if len(cast(list[object], entries)) > MAX_CATEGORIES:
        raise FinThesisError(f"Define at most {MAX_CATEGORIES} categories.")
    result: list[Category] = []
    seen: set[str] = set()
    for index, entry in enumerate(cast(list[object], entries), start=1):
        value = cast(dict[str, Any], entry) if isinstance(entry, dict) else {}
        label = f"Category {index} ({value.get('id', 'no id')})"
        try:
            category = Category.model_validate(value)
        except ValidationError as exc:
            raise FinThesisError(f"{label}: {describe(exc)}") from None
        if category.id in seen:
            raise FinThesisError(f"{label}: this identifier appears twice.")
        seen.add(category.id)
        result.append(category)
    return result, [str(item) for item in cast(list[object], disabled)]


def describe(exc: ValidationError) -> str:
    error = exc.errors()[0]
    field = ".".join(str(part) for part in error["loc"])
    message = error["msg"].removeprefix("Value error, ")
    return f"{field}: {message}" if field else message


@lru_cache(maxsize=1)
def builtin() -> tuple[Category, ...]:
    categories, _ = parse(BUILTIN.read_text(encoding="utf-8"))
    return tuple(categories)


def serialize(
    categories: Sequence[Category],
    disabled: Sequence[str] = (),
    bases: dict[str, int] | None = None,
) -> str:
    document = tomlkit.document()
    document["schema_version"] = SCHEMA_VERSION
    if disabled:
        document["disabled"] = sorted(disabled)
    entries = tomlkit.aot()
    for category in categories:
        table = tomlkit.table()
        value = category.model_dump(exclude_defaults=True, include=set(Category.model_fields))
        value.update(id=category.id, name=category.name)
        if bases and category.id in bases:
            value["revision"] = bases[category.id]
        for key, item in value.items():
            table[key] = item
        entries.append(table)  # pyright: ignore[reportUnknownMemberType]
    if categories:
        document["categories"] = entries
    return tomlkit.dumps(document)


class Definitions:
    """Built-in categories plus one user-owned TOML file of customizations.

    A user entry with a built-in identifier replaces that category and records the
    built-in revision it was based on. An unreadable user file is reported and
    never rewritten.
    """

    def __init__(self, folder: Path) -> None:
        self.path = folder / "categories.toml"

    def _read(self) -> tuple[list[Category], list[str]]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return [], []
        except (OSError, UnicodeError) as exc:
            raise FinThesisError(f"Cannot read your discovery rules: {exc}") from None
        return parse(text)

    def load(self) -> tuple[list[CategoryView], str | None]:
        problem: str | None = None
        try:
            user, disabled = self._read()
        except FinThesisError as exc:
            user, disabled = [], []
            problem = f"{exc} Built-in rules are in use; correct {self.path} to restore yours."
        overrides = {item.id: item for item in user}
        result: list[CategoryView] = []
        for item in builtin():
            override = overrides.pop(item.id, None)
            chosen = override or item
            view = CategoryView(
                **chosen.model_dump(),
                origin="override" if override else "builtin",
                builtin_updated=bool(override and override.revision < item.revision),
            )
            result.append(view)
        result += [
            CategoryView(**item.model_dump(), origin="custom") for item in overrides.values()
        ]
        for view in result:
            if view.id in disabled:
                view.enabled = False
        return result, problem

    def fingerprint(self) -> str:
        views, _ = self.load()
        payload = "\n".join(view.model_dump_json() for view in views)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _write(self, user: list[Category], disabled: list[str]) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.path.parent) as pending:
            staged = Path(pending) / "categories.toml"
            staged.write_text(serialize(user, disabled), encoding="utf-8")
            os.chmod(staged, 0o600)
            staged.replace(self.path)

    def save(self, category: Category) -> None:
        user, disabled = self._read()
        base = next((item for item in builtin() if item.id == category.id), None)
        stored = Category(**category.model_dump(include=set(Category.model_fields)))
        if base:
            stored.revision = base.revision
        position = next((i for i, item in enumerate(user) if item.id == stored.id), None)
        if position is None:
            user.append(stored)
        else:
            user[position] = stored
        disabled = [item for item in disabled if item != stored.id]
        if not stored.enabled:
            disabled.append(stored.id)
        self._write(user, disabled)

    def set_enabled(self, identity: str, enabled: bool) -> None:
        user, disabled = self._read()
        views, _ = self.load()
        if identity not in {view.id for view in views}:
            raise FinThesisError("Unknown discovery category.")
        for item in user:
            if item.id == identity:
                item.enabled = enabled
        disabled = [item for item in disabled if item != identity]
        if not enabled:
            disabled.append(identity)
        self._write(user, disabled)

    def remove(self, identity: str) -> None:
        """Delete a custom category, or restore a built-in one."""
        user, disabled = self._read()
        self._write(
            [item for item in user if item.id != identity],
            [item for item in disabled if item != identity],
        )

    def restore_defaults(self) -> None:
        """Re-enable every built-in and drop overrides. Custom categories remain."""
        user, disabled = self._read()
        defaults = {item.id for item in builtin()}
        self._write(
            [item for item in user if item.id not in defaults],
            [item for item in disabled if item not in defaults],
        )

    def export(self) -> str:
        user, disabled = self._read()
        return serialize(user, disabled)

    def import_rules(self, text: str, *, replace: bool) -> list[str]:
        incoming, incoming_disabled = parse(text)
        user, disabled = self._read()
        existing = {item.id for item in user}
        clashes = sorted(item.id for item in incoming if item.id in existing)
        if clashes and not replace:
            raise FinThesisError(
                "You already customized "
                + ", ".join(clashes[:5])
                + ". Confirm replacement to import these rules."
            )
        merged = {item.id: item for item in user}
        merged.update({item.id: item for item in incoming})
        names = {item.id for item in incoming}
        kept = [item for item in disabled if item not in names]
        self._write(list(merged.values()), sorted(set(kept) | set(incoming_disabled)))
        return sorted(names)
