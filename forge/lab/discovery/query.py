"""Faceted search and transparent sorting over the loaded catalogue.

Values selected inside one facet are OR; different facets are AND. Facet counts
apply every *other* facet, so they show what choosing a value would return.
Popularity never depends on how many categories or queries found a repository.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from .associations import Association
from .definitions import Subject, normalize_text
from .models import Filters, PackageState, Repository, ResourceType, Sort

RECENT_DAYS = 90
NEW_DAYS = 365
GROWTH_BASELINE = 50
_PRIORITY: tuple[PackageState, ...] = (
    "managed",
    "update",
    "installed",
    "available",
    "incompatible",
    "unknown",
)


@dataclass
class Entry:
    repository: Repository
    subject: Subject
    first_seen: str
    kind: ResourceType
    ecosystems: list[str]
    release_at: str | None = None
    unavailable: bool = False
    categories: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    packages: list[Association] = field(default_factory=list[Association])
    package_checked: bool = False
    saved: bool = False
    collections: set[str] = field(default_factory=set[str])
    growth7: tuple[int, int] | None = None
    growth30: tuple[int, int] | None = None

    @property
    def id(self) -> int:
        return self.repository.id

    def relative_growth(self) -> float | None:
        """30-day change relative to the earlier count, for repositories with 50+ stars."""
        if not self.growth30 or self.growth30[1] < GROWTH_BASELINE:
            return None
        return self.growth30[0] / self.growth30[1]


@dataclass
class Environment:
    """The selected interpreter, as far as package states need it."""

    id: str
    name: str
    python: str
    installed: dict[str, str]
    managed: set[str]
    protected: bool = False


def distribution_state(
    association: Association, environment: Environment, newer: Callable[[str, str], bool]
) -> PackageState:
    name = association.distribution
    if name in environment.managed:
        return "managed"
    best = association.compatible.get(environment.python)
    installed = environment.installed.get(name)
    if installed is not None:
        return "update" if best and newer(best, installed) else "installed"
    if best:
        return "available"
    return "incompatible" if association.checked else "unknown"


def package_state(
    entry: Entry, environment: Environment | None, newer: Callable[[str, str], bool]
) -> PackageState:
    confirmed = [item for item in entry.packages if item.status == "confirmed"]
    if not confirmed:
        return "repository" if entry.package_checked else "unchecked"
    if environment is None:
        return "unknown"
    states = {distribution_state(item, environment, newer) for item in confirmed}
    return next(state for state in _PRIORITY if state in states)


def moment(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def relevance(entry: Entry, phrase: str, words: Sequence[str]) -> int | None:
    """Higher is better; ``None`` when any query word is absent.

    Exact name 1000, exact package name 900, name prefix 600, name contains 400,
    full name 300, then per word: topic 30, name 20, owner 10, description 5.
    """
    repository = entry.repository
    name = repository.name.casefold()
    full = repository.full_name.casefold()
    packages = [item.distribution for item in entry.packages]
    topics = " ".join(repository.topics)
    haystack = " ".join(
        (full, topics, " ".join(packages), (repository.description or "").casefold())
    )
    normalized = entry.subject.text + normalize_text(haystack)
    if not all(word in haystack or f" {word} " in normalized for word in words):
        return None
    score = 0
    if phrase in (name, full):
        score += 1000
    elif phrase in packages:
        score += 900
    elif name.startswith(phrase):
        score += 600
    elif phrase in name:
        score += 400
    elif phrase in full:
        score += 300
    for word in words:
        if any(word == topic for topic in repository.topics):
            score += 30
        elif word in name:
            score += 20
        elif word in repository.owner.casefold():
            score += 10
        else:
            score += 5
    return score


def _predicates(
    filters: Filters, states: Mapping[int, PackageState], now: datetime
) -> dict[str, Callable[[Entry], bool]]:
    result: dict[str, Callable[[Entry], bool]] = {}
    if filters.categories:
        wanted = set(filters.categories)
        if filters.category_mode == "all":
            result["categories"] = lambda e: wanted <= e.categories.keys()
        else:
            result["categories"] = lambda e: bool(wanted & e.categories.keys())
    if filters.languages:
        languages = set(filters.languages)
        result["languages"] = lambda e: (e.repository.language or "Unknown") in languages
    if filters.types:
        types = set(filters.types)
        result["types"] = lambda e: e.kind in types
    if filters.ecosystems:
        ecosystems = set(filters.ecosystems)
        result["ecosystems"] = lambda e: bool(ecosystems.intersection(e.ecosystems))
    if filters.licenses:
        licenses = set(filters.licenses)
        result["licenses"] = lambda e: (e.repository.license or "Unknown") in licenses
    if filters.status:
        result["status"] = lambda e: bool(set(filters.status) & statuses(e, now))
    if filters.packages:
        chosen = set(filters.packages)
        result["packages"] = lambda e: states[e.id] in chosen
    if filters.min_stars:
        result["min_stars"] = lambda e: e.repository.stars >= filters.min_stars
    if filters.updated_within:
        limit = (now - timedelta(days=filters.updated_within)).timestamp()
        result["updated_within"] = lambda e: (moment(e.repository.pushed_at) or 0) >= limit
    return result


def statuses(entry: Entry, now: datetime) -> set[str]:
    repository = entry.repository
    result = {"archived" if repository.archived else "active"}
    result.add("fork" if repository.fork else "original")
    pushed, created = moment(repository.pushed_at), moment(repository.created_at)
    if pushed and now.timestamp() - pushed <= RECENT_DAYS * 86400:
        result.add("recent")
    if created and now.timestamp() - created <= NEW_DAYS * 86400:
        result.add("new")
    return result


def _order(sort: Sort, scores: dict[int, int]) -> Callable[[Entry], tuple[object, ...]]:
    """Ascending keys. Unknown values sort last; stars then identity break ties."""

    def descending(value: float | None) -> tuple[int, float]:
        return (1, 0) if value is None else (0, -value)

    def key(entry: Entry) -> tuple[object, ...]:
        repository = entry.repository
        tie = (-repository.stars, repository.id)
        match sort:
            case "stars":
                return tie
            case "forks":
                return (-repository.forks, *tie)
            case "updated":
                return (*descending(moment(repository.pushed_at)), *tie)
            case "created":
                return (*descending(moment(repository.created_at)), *tie)
            case "discovered":
                return (*descending(moment(entry.first_seen)), *tie)
            case "release":
                return (*descending(moment(entry.release_at)), *tie)
            case "name":
                return (repository.name.casefold(), repository.full_name.casefold(), repository.id)
            case "trending7":
                return (*descending(entry.growth7[0] if entry.growth7 else None), *tie)
            case "trending30":
                return (*descending(entry.growth30[0] if entry.growth30 else None), *tie)
            case "growth":
                return (*descending(entry.relative_growth()), *tie)
            case "relevance":
                return (-scores.get(repository.id, 0), *tie)

    return key


@dataclass
class Outcome:
    entries: list[Entry]
    sort: Sort
    facets: dict[str, dict[str, int]]
    states: dict[int, PackageState]


def run(
    entries: Iterable[Entry],
    filters: Filters,
    *,
    environment: Environment | None = None,
    newer: Callable[[str, str], bool] = lambda a, b: a != b,
    now: datetime | None = None,
    facets: bool = True,
) -> Outcome:
    now = now or datetime.now(UTC)
    words = normalize_text(filters.q).split()
    phrase = filters.q.strip().casefold()
    scores: dict[int, int] = {}
    population: list[Entry] = []
    for entry in entries:
        if phrase:
            score = relevance(entry, phrase, words or [phrase])
            if score is None:
                continue
            scores[entry.id] = score
        population.append(entry)
    states: dict[int, PackageState] = {
        entry.id: package_state(entry, environment, newer) for entry in population
    }
    predicates = _predicates(filters, states, now)
    failures = {
        entry.id: [name for name, test in predicates.items() if not test(entry)]
        for entry in population
    }
    matched = [entry for entry in population if not failures[entry.id]]
    sort: Sort = filters.sort or ("relevance" if phrase else "stars")
    matched.sort(key=_order(sort, scores))
    counts: dict[str, dict[str, int]] = {}
    if facets:
        values: dict[str, Callable[[Entry], Iterable[str]]] = {
            "categories": lambda e: e.categories.keys(),
            "languages": lambda e: (e.repository.language or "Unknown",),
            "types": lambda e: (e.kind,),
            "ecosystems": lambda e: e.ecosystems,
            "licenses": lambda e: (e.repository.license or "Unknown",),
            "status": lambda e: statuses(e, now),
            "packages": lambda e: (states[e.id],),
        }
        for name, read in values.items():
            tally: Counter[str] = Counter()
            for entry in population:
                failed = failures[entry.id]
                if not failed or failed == [name]:
                    tally.update(read(entry))
            counts[name] = dict(tally.most_common())
    return Outcome(matched, sort, counts, states)
