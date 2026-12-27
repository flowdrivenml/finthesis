"""Faceted search and transparent sorting over the loaded catalogue.

Values selected inside one facet are OR; different facets are AND. Facet counts
apply every *other* facet, so they show what choosing a value would return.
Popularity never depends on how many categories or queries found a repository.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from .associations import Association
from .definitions import Subject, normalize_text
from .models import Decision, Filters, PackageState, Repository, ResourceType, Sort
from .relevance import Verdict
from .safety import Sign
from .specializations import Fit, Specialization, best

RECENT_DAYS = 90
NEW_DAYS = 365
ACTIVE_DAYS = 365
GROWTH_BASELINE = 50
OWNER_LIMIT = 2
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
    # Matches that count only in the Emerging and Learn views.
    emerging: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    learn: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    packages: list[Association] = field(default_factory=list[Association])
    package_checked: bool = False
    saved: bool = False
    decision: Decision | None = None
    verdict: Verdict = field(default_factory=lambda: Verdict(label="trading"))
    collections: set[str] = field(default_factory=set[str])
    growth7: tuple[int, int] | None = None
    growth30: tuple[int, int] | None = None
    # A trading bot, which popularity never ranks and suggestions never show untrusted.
    bot: bool = False
    clone: bool = False
    trusted: bool = False
    warnings: list[Sign] = field(default_factory=list[Sign])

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
    filters: Filters,
    states: Mapping[int, PackageState],
    now: datetime,
    fits: Mapping[int, Fit],
) -> dict[str, Callable[[Entry], bool]]:
    result: dict[str, Callable[[Entry], bool]] = {}
    if filters.specializations:
        result["specializations"] = lambda e: e.id in fits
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


LEARNING: frozenset[ResourceType] = frozenset(
    {"educational", "research", "notebook", "curated-list"}
)


def viewed(entries: Iterable[Entry], filters: Filters) -> list[Entry]:
    """Membership as the chosen view counts it. Ordinary views are unchanged."""
    found = list(entries)
    if filters.emerging:
        found = [replace(e, categories=e.emerging) for e in found if e.emerging]
    if filters.learn:
        found = [
            replace(e, categories={**e.learn, **e.categories}) if e.learn else e
            for e in found
            if e.kind in LEARNING
        ]
    return found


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


def _order(
    sort: Sort, scores: dict[int, int], fits: Mapping[int, Fit], now: datetime
) -> Callable[[Entry], tuple[object, ...]]:
    """Ascending keys. Unknown values sort last; stars then identity break ties."""

    def descending(value: float | None) -> tuple[int, float]:
        return (1, 0) if value is None else (0, -value)

    def key(entry: Entry) -> tuple[object, ...]:
        repository = entry.repository
        # Stars and forks can be bought, and scam bots often show many: bots are
        # ordered by recent activity, after everything that is not a bot.
        popular = None if entry.bot else repository.stars
        tie = (
            entry.clone,
            entry.bot,
            -(moment(repository.pushed_at) or 0) if popular is None else -popular,
            repository.id,
        )
        match sort:
            case "stars":
                return tie
            case "forks":
                return (entry.clone, entry.bot, 0 if entry.bot else -repository.forks, *tie)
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
            case "trending7" | "trending30" | "growth":
                change = entry.growth7 if sort == "trending7" else entry.growth30
                value = (
                    entry.relative_growth() if sort == "growth" else change[0] if change else None
                )
                return (entry.clone, entry.bot, *descending(None if entry.bot else value), *tie)
            case "fit":
                fit = fits.get(repository.id)
                pushed = moment(repository.pushed_at) or 0
                active = now.timestamp() - pushed <= ACTIVE_DAYS * 86400
                return (entry.clone, *(fit.order() if fit else (9, 9, True)), not active, *tie)
            case "relevance":
                return (-scores.get(repository.id, 0), *tie)

    return key


def _spread(entries: list[Entry], fits: Mapping[int, Fit]) -> list[Entry]:
    """Within one role, move an owner's third and later repositories to the end."""
    seen: Counter[tuple[str, str]] = Counter()
    kept: dict[str, list[Entry]] = {}
    later: dict[str, list[Entry]] = {}
    for entry in entries:
        role = fits[entry.id].role if entry.id in fits else ""
        owner = (role, entry.repository.owner.casefold())
        seen[owner] += 1
        target = kept if seen[owner] <= OWNER_LIMIT else later
        target.setdefault(role, []).append(entry)
    return [entry for role in kept for entry in kept[role] + later.get(role, [])]


@dataclass
class Outcome:
    entries: list[Entry]
    sort: Sort
    facets: dict[str, dict[str, int]]
    states: dict[int, PackageState]
    fits: dict[int, Fit] = field(default_factory=dict[int, Fit])


def run(
    entries: Iterable[Entry],
    filters: Filters,
    *,
    environment: Environment | None = None,
    newer: Callable[[str, str], bool] = lambda a, b: a != b,
    now: datetime | None = None,
    facets: bool = True,
    specializations: Mapping[str, Specialization] | None = None,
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
    chosen = [item for key in filters.specializations if (item := (specializations or {}).get(key))]
    fits: dict[int, Fit] = {}
    if chosen:
        for entry in population:
            if found := best(chosen, entry.subject, entry.categories):
                fits[entry.id] = found
    predicates = _predicates(filters, states, now, fits)
    failures = {
        entry.id: [name for name, test in predicates.items() if not test(entry)]
        for entry in population
    }
    matched = [entry for entry in population if not failures[entry.id]]
    default: Sort = "relevance" if phrase else "fit" if chosen else "stars"
    sort: Sort = filters.sort or default
    if sort == "fit" and not chosen:
        sort = "stars"
    matched.sort(key=_order(sort, scores, fits, now))
    if sort == "fit":
        matched = _spread(matched, fits)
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
    return Outcome(matched, sort, counts, states, fits)
