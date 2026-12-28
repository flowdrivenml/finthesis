"""The local research catalogue: queries, personal library and explicit refreshes."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import lru_cache
from importlib.metadata import distributions
from pathlib import Path
from typing import Literal

import httpx
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field

from forge.lab.environments import management, package_index, selection
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from . import (
    associations,
    classify,
    notes,
    osv,
    query,
    relevance,
    reported,
    safety,
    specializations,
)
from .definitions import NAMED, Category, CategoryView, Definitions, Rule, Subject, builtin
from .github import GitHub, NotFound
from .login import Login, LoginStatus
from .models import Decision, Filters, PackageState, Reason, Repository, Sort
from .notes import ProjectNote
from .relevance import Label
from .specializations import Fit, Specialization
from .store import Store
from .sync import EMERGING_STARS, Mode, Synchronizer, SyncStatus, TradingFirst, emerging_since, plan

PAGE_SIZE = 24
STAR_PAGES = 10
MAX_COLLECTIONS = 200
BROAD_SHARE = 0.4
HEAVY_OVERLAP = 0.8


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filters: Filters = Field(default_factory=Filters)
    scope: Literal["all", "saved", "collection", "stars", "ids"] = "all"
    reference: str = Field(default="", max_length=64)
    ids: list[int] = Field(default_factory=list[int], max_length=200)
    environment: str = Field(default=selection.STANDARD, max_length=36)
    page: int = Field(default=1, ge=1, le=10_000)
    page_size: int = Field(default=PAGE_SIZE, ge=1, le=96)
    # Suggestion views show trading projects; general tools are asked for separately.
    relevance: Literal["trading", "tool"] = "trading"


class PackageSummary(BaseModel):
    state: PackageState
    distribution: str | None = None
    installed: str | None = None
    compatible: str | None = None
    others: int = 0


class Card(BaseModel):
    # Dated facts about this project, each with where it was read.
    notes: list[ProjectNote] = Field(default_factory=list[ProjectNote])
    id: int
    full_name: str
    owner: str
    name: str
    owner_id: int
    avatar: bool
    description: str | None
    language: str | None
    topics: list[str]
    stars: int
    forks: int
    license: str | None
    archived: bool
    fork: bool
    unavailable: bool
    created_at: str | None
    pushed_at: str | None
    release_at: str | None
    first_seen: str
    url: str
    kind: str
    ecosystems: list[str]
    categories: list[str]
    saved: bool
    package: PackageSummary
    growth7: int | None
    growth30: int | None
    growth_percent: float | None
    fit: Fit | None = None
    decision: Decision | None = None
    relevance: Label = "trading"
    evidence: list[str] = Field(default_factory=list[str])
    bot: bool = False
    trusted: bool = False
    warnings: list[safety.Sign] = Field(default_factory=list[safety.Sign])


class SearchResponse(BaseModel):
    total: int
    page: int
    page_size: int
    sort: Sort
    results: list[Card]
    facets: dict[str, dict[str, int]]
    problem: str | None = None
    # General tools matching the same search, when trading results were asked for.
    tools: int = 0
    # Bots left out of this view because the reader has not marked them trusted.
    bots_left_out: int = 0


class PackageDetail(BaseModel):
    distribution: str
    status: str
    evidence: str
    summary: str | None
    latest: str | None
    state: PackageState | None
    installed: str | None
    compatible: str | None
    checked: bool
    pypi_url: str


class Match(BaseModel):
    category: str
    matched: list[str]


class RepositoryDetail(BaseModel):
    card: Card
    topics: list[str]
    homepage: str | None
    reasons: list[Match]
    found_by: list[str]
    packages: list[PackageDetail]
    packages_checked: bool
    collections: list[str]
    starred_by: list[str]
    aliases: list[str]
    history: list[tuple[str, int]]


class Release(BaseModel):
    tag: str
    name: str
    published_at: str | None
    prerelease: bool
    url: str | None
    notes: str | None


class Readme(BaseModel):
    html: str
    fetched_at: float
    stale: bool = False
    message: str | None = None


class CategorySummary(CategoryView):
    count: int = 0
    queries: int = 0
    limited: int = 0
    refreshed_at: float | None = None


class CollectionSummary(BaseModel):
    id: str
    name: str
    kind: Literal["static", "smart"]
    pinned: bool
    count: int
    filters: Filters | None = None
    problem: str | None = None


class StarAccount(BaseModel):
    username: str
    imported_at: str
    count: int
    truncated: bool


class SpecializationSummary(Specialization):
    count: int = 0
    following: bool = False
    extra_requests: int = 0
    refreshed_at: float | None = None


class Hidden(BaseModel):
    id: int
    name: str
    description: str | None
    reason: Reason | None
    decided_at: str
    cached: bool


class Overview(BaseModel):
    repositories: int
    saved: int
    hidden: int = 0
    categories: list[CategorySummary]
    collections: list[CollectionSummary]
    stars: list[StarAccount]
    sync: SyncStatus
    history_days: int
    # Emerging lists projects created from this day.
    emerging_since: str
    rules_problem: str | None = None
    specializations: list[SpecializationSummary] = Field(
        default_factory=list[SpecializationSummary]
    )
    specializations_problem: str | None = None


class Overlap(BaseModel):
    category: str
    name: str
    shared: int
    share: float


class PreviewMatch(BaseModel):
    id: int
    full_name: str
    stars: int
    matched: list[str]


class RulePreview(BaseModel):
    total: int
    catalogue: int
    unique: int
    sample: list[PreviewMatch]
    overlaps: list[Overlap]
    warnings: list[str]


class GitHubResults(BaseModel):
    ids: list[int]
    total: int
    limited: bool


def _folder(variable: str, fallback: str) -> Path:
    configured = os.environ.get(variable)
    base = Path(configured).expanduser() if configured else Path.home() / fallback
    return base / "finthesis" / "discover"


def data_folder() -> Path:
    return _folder("XDG_DATA_HOME", ".local/share")


def cache_folder() -> Path:
    return _folder("XDG_CACHE_HOME", ".cache")


def newer(candidate: str, installed: str) -> bool:
    try:
        return Version(candidate) > Version(installed)
    except InvalidVersion:
        return False


@lru_cache(maxsize=1)
def _standard_packages() -> dict[str, str]:
    result: dict[str, str] = {}
    for item in distributions():
        name = item.metadata.get("Name")
        if name:
            result[str(canonicalize_name(name))] = item.version
    return result


# Topics and words that keep curated lists out of ordinary categories.
LISTS = frozenset({"awesome", "awesome-list"})


def trading_hint(categories: dict[str, list[str]], shows: dict[str, set[str]]) -> str:
    """A reason enough to show a project that no other category holds."""
    if not categories or not categories.keys() <= shows.keys():
        return ""
    for identity, reasons in categories.items():
        for reason in reasons:
            if reason.partition(": ")[2] in shows[identity]:
                return reason
    return ""


def referenced(entry: query.Entry) -> bool:
    return bool(entry.categories or entry.saved or entry.collections or entry.decision == "trading")


def offered(entry: query.Entry, label: str = "trading") -> bool:
    """What suggestion views show and count."""
    return suggested(entry) and entry.verdict.label == label


def suggested(entry: query.Entry) -> bool:
    """Whether discovery may offer this repository. The reader's removal always wins."""
    return entry.decision != "hidden"


class Discovery:
    def __init__(
        self,
        paths: ProjectPaths,
        *,
        data: Path | None = None,
        cache: Path | None = None,
        github: GitHub | None = None,
        packages: package_index.PackageCatalog | None = None,
        osv_client: Callable[[], httpx.Client] = osv.client,
        login: Login | None = None,
    ) -> None:
        self.paths = paths
        self.store = Store(data or data_folder(), cache or cache_folder())
        self.definitions = Definitions(self.store.data)
        self.login = login or Login()
        self.github = github or GitHub(token=self.login.token, expired=self.login.expired)
        self.login.identify = self.github.user
        self.login.changed = self.github.limits.clear
        self.packages = packages or package_index.catalog
        self.osv_client = osv_client
        self.synchronizer = Synchronizer(
            self.store,
            self.github,
            classify=self.classify,
            core=self._followed_core,
            categories=lambda: self.definitions.load()[0],
            active=self._active,
            trading=self._trading,
        )
        self._lock = threading.RLock()
        self._loaded: tuple[tuple[str, str, str], dict[int, query.Entry]] | None = None
        self._rules_read: tuple[str, relevance.Relevance, str | None] | None = None
        self._restored = False

    # Relevance

    def relevance(self) -> tuple[str, relevance.Relevance, str | None]:
        """``(fingerprint, rules, problem)``, re-read when a rules file changes."""
        key = relevance.fingerprint(self.store.data)
        if not self._rules_read or self._rules_read[0] != key:
            self._rules_read = (key, *relevance.load(self.store.data))
        return self._rules_read

    def _trading(self) -> TradingFirst:
        rules = self.relevance()[1]
        search = rules.search
        return TradingFirst(
            rules.general,
            tuple(search.trading_topics),
            search.pages,
            tuple(search.pair_with),
            search.min_stars,
        )

    # Specializations

    def specializations(self) -> dict[str, Specialization]:
        return {item.id: item for item in specializations.load(self.store.data)[0]}

    def _active(self, category: Category) -> bool:
        return not category.on_demand or category.id in specializations.active_categories(
            self.specializations().values(), self.store.following()
        )

    def follow(self, identity: str, following: bool) -> None:
        """Remember a choice. Searching GitHub stays a separate, explicit request."""
        if following and identity not in self.specializations():
            raise FinThesisError("This specialization no longer exists.")
        self.store.set_following(identity, following)

    def _specialization_summaries(
        self, entries: dict[int, query.Entry], categories: Sequence[CategorySummary]
    ) -> tuple[list[SpecializationSummary], str | None]:
        items, problem = specializations.load(self.store.data)
        following = set(self.store.following())
        followed = specializations.active_categories(items, following)
        known: dict[str, CategorySummary] = {c.id: c for c in categories}
        base = [c for c in categories if not c.on_demand or c.id in followed]
        present = {c.id for c in base}
        trading = self._trading()
        before = sum(q.pages for q in plan(base, trading, discover=True))
        result: list[SpecializationSummary] = []
        for item in items:
            wanted = set(item.categories())
            extra = [known[c] for c in item.categories() if c in known and c not in present]
            times = [known[c].refreshed_at for c in wanted if c in known and known[c].enabled]
            searched = [at for at in times if at is not None]
            result.append(
                SpecializationSummary(
                    **item.model_dump(),
                    count=sum(1 for e in entries.values() if wanted & e.categories.keys()),
                    following=item.id in following,
                    extra_requests=sum(
                        q.pages for q in plan([*base, *extra], trading, discover=True)
                    )
                    - before
                    if extra
                    else 0,
                    # Until every category was searched once, results are incomplete.
                    refreshed_at=min(searched) if len(searched) == len(times) and times else None,
                )
            )
        return result, problem

    # Classification

    def _rules(self) -> list[Rule]:
        return [Rule(item) for item in self.definitions.load()[0] if item.enabled]

    def _definitions_key(self) -> str:
        # Activity windows move with time, so matches are recomputed daily.
        return (
            self.definitions.fingerprint()
            + self.relevance()[0]
            + datetime.now(UTC).date().isoformat()
        )

    def _followed_core(self) -> list[str]:
        known = self.specializations()
        return [
            category
            for key in self.store.following()
            if key in known
            for category in known[key].categories("core")
        ]

    def classify(self, repositories: Sequence[Repository]) -> None:
        rules = self._rules()
        judge = self.relevance()[1]
        known = {item.id for item in builtin()}
        floor = judge.search.min_stars
        # A star floor keeps general noise out; trading projects need only a small one.
        lowered = [
            Rule(rule.category.model_copy(update={"min_stars": floor}))
            if rule.category.id in judge.general and rule.category.min_stars > floor
            else rule
            for rule in rules
        ]
        since = emerging_since(datetime.now(UTC).date()).isoformat()
        small = [
            Rule(
                rule.category.model_copy(
                    update={"min_stars": min(rule.category.min_stars, EMERGING_STARS)}
                )
            )
            for rule in rules
        ]
        # Curated lists are excluded almost everywhere; Learn lets them back in.
        lists = [
            Rule(
                rule.category.model_copy(
                    update={
                        "excluded_topics": [
                            x for x in rule.category.excluded_topics if x not in LISTS
                        ],
                        "excluded_keywords": [
                            x for x in rule.category.excluded_keywords if x not in LISTS
                        ],
                    }
                )
            )
            for rule in lowered
        ]
        with self.store.cache() as db:
            for item in repositories:
                subject = Subject(item)
                trading = judge.judge(subject, (), builtin=known).label == "trading"
                db.execute("DELETE FROM category_match WHERE repository_id=?", (item.id,))
                db.executemany(
                    "INSERT INTO category_match VALUES (?, ?, ?)",
                    [
                        (rule.category.id, item.id, json.dumps(reasons))
                        for rule in (lowered if trading else rules)
                        if (reasons := rule.evaluate(subject)) is not None
                    ],
                )
                views = {
                    "emerging_match": small if (item.created_at or "") >= since else [],
                    "learn_match": lists if classify.resource_type(item) == "curated-list" else [],
                }
                for table, chosen in views.items():
                    db.execute(f"DELETE FROM {table} WHERE repository_id=?", (item.id,))
                    db.executemany(
                        f"INSERT INTO {table} VALUES (?, ?, ?)",
                        [
                            (rule.category.id, item.id, json.dumps(reasons))
                            for rule in chosen
                            if (reasons := rule.evaluate(subject)) is not None
                        ],
                    )
            self.store.bump(db)

    def _ensure_classified(self) -> None:
        """Recompute every association after rules change. Repositories are kept."""
        if not self._restored:
            self.store.restore_kept()
            self._restored = True
        key = self._definitions_key()
        if self.store.meta("definitions") == key:
            return
        with self.store.cache() as db:
            rows = db.execute("SELECT data FROM repository").fetchall()
            for table in ("category_match", "emerging_match", "learn_match"):
                db.execute(f"DELETE FROM {table}")
        self.classify([Repository.model_validate_json(row[0]) for row in rows])
        self.store.set_meta("definitions", key)

    # Snapshot

    def entries(self) -> dict[int, query.Entry]:
        with self._lock:
            self._ensure_classified()
            rules_key, judge, _ = self.relevance()
            revision = (*self.store.revision(), rules_key)
            if self._loaded and self._loaded[0] == revision:
                return self._loaded[1]
            result: dict[int, query.Entry] = {}
            with self.store.cache() as db:
                for data, first_seen, release_at, unavailable in db.execute(
                    "SELECT data, first_seen, release_at, unavailable FROM repository"
                ):
                    item = Repository.model_validate_json(data)
                    result[item.id] = query.Entry(
                        item,
                        Subject(item),
                        first_seen,
                        classify.resource_type(item),
                        classify.ecosystems(item),
                        release_at=release_at,
                        unavailable=bool(unavailable),
                        packages=associations.mapped(item),
                    )
                for category, identity, reasons in db.execute("SELECT * FROM category_match"):
                    if entry := result.get(identity):
                        entry.categories[category] = json.loads(reasons)
                for category, identity, reasons in db.execute("SELECT * FROM emerging_match"):
                    if entry := result.get(identity):
                        entry.emerging[category] = json.loads(reasons)
                for category, identity, reasons in db.execute("SELECT * FROM learn_match"):
                    if entry := result.get(identity):
                        entry.learn[category] = json.loads(reasons)
                checked = {r[0] for r in db.execute("SELECT repository_id FROM package_check")}
                readmes: dict[int, str] = dict(
                    db.execute("SELECT repository_id, body FROM document WHERE kind='readme'")
                )
                found: dict[int, list[associations.Association]] = {}
                for identity, info in db.execute("SELECT repository_id, info FROM association"):
                    found.setdefault(identity, []).append(
                        associations.Association.model_validate_json(info)
                    )
            for identity in checked:
                if entry := result.get(identity):
                    entry.package_checked = True
                    stored = found.get(identity, [])
                    names = {item.distribution for item in stored}
                    entry.packages = stored + [
                        item for item in entry.packages if item.distribution not in names
                    ]
            with self.store.library() as db:
                for (identity,) in db.execute("SELECT repository_id FROM bookmark"):
                    if entry := result.get(identity):
                        entry.saved = True
                for collection, identity in db.execute(
                    "SELECT collection_id, repository_id FROM member"
                ):
                    if entry := result.get(identity):
                        entry.collections.add(collection)
            if named := reported.reports():
                for identity, entry in result.items():
                    if source := named.get(entry.repository.full_name.casefold()):
                        self.store.hide_reported(
                            identity,
                            entry.repository.full_name,
                            reported.note(source, entry.repository.description),
                        )
            for identity, decision in self.store.decisions().items():
                if entry := result.get(identity):
                    entry.decision = decision
            known = {item.id for item in builtin()}
            shows = {
                item.id: set(item.shows_trading)
                for item in self.definitions.load()[0]
                if item.shows_trading
            }
            for entry in result.values():
                entry.verdict = judge.judge(
                    entry.subject,
                    # A repository only Emerging or Learn knows is judged by those.
                    entry.categories or {**entry.learn, **entry.emerging},
                    builtin=known,
                    tagged=entry.decision == "trading",
                    named=any(NAMED in reasons for reasons in entry.categories.values()),
                    hint=trading_hint(entry.categories, shows),
                )
            growth = self.store.growth()
            for identity, entry in result.items():
                entry.growth7 = growth[7].get(identity)
                entry.growth30 = growth[30].get(identity)
            trusted = self.store.trusted()
            for identity, entry in result.items():
                entry.clone = safety.is_clone(entry.repository, entry.categories)
                entry.bot = entry.verdict.label == "trading" and safety.is_bot(
                    entry.repository, entry.categories
                )
                entry.trusted = identity in trusted
            bots = [entry for entry in result.values() if entry.bot]
            alike = safety.identical(entry.repository for entry in bots)
            for entry in bots:
                entry.warnings = safety.signs(
                    entry.repository, safety.plain(readmes.get(entry.id, ""))
                )
                if entry.id in alike:
                    entry.warnings.append(alike[entry.id])
            self._loaded = (revision, result)
            return result

    def entry(self, identity: int) -> query.Entry:
        entry = self.entries().get(identity)
        if not entry:
            raise FinThesisError("This repository is not in the local catalogue.")
        return entry

    # Environments

    def environment(self, identity: str) -> query.Environment:
        source = management.source_checkout(self.paths)
        managed = management.managed_names(source)
        if identity == selection.STANDARD:
            return query.Environment(
                identity,
                "Standard research",
                f"{sys.version_info.major}.{sys.version_info.minor}",
                _standard_packages(),
                managed,
                protected=True,
            )
        record = selection.load(self.paths, identity)
        installed = {
            str(canonicalize_name(name)): version
            for name, _, version in (pin.partition("==") for pin in record.lock.packages)
        }
        return query.Environment(identity, record.name, record.lock.python, installed, managed)

    # Queries

    def _summary(self, entry: query.Entry, environment: query.Environment) -> PackageSummary:
        state = query.package_state(entry, environment, newer)
        confirmed = [item for item in entry.packages if item.status == "confirmed"]
        if not confirmed:
            return PackageSummary(state=state)
        own = canonicalize_name(entry.repository.name)
        chosen = next(
            (
                item
                for item in confirmed
                if query.distribution_state(item, environment, newer) == state
                and item.distribution == own
            ),
            next(
                item
                for item in confirmed
                if query.distribution_state(item, environment, newer) == state
            ),
        )
        return PackageSummary(
            state=state,
            distribution=chosen.distribution,
            installed=environment.installed.get(chosen.distribution),
            compatible=chosen.compatible.get(environment.python),
            others=len(confirmed) - 1,
        )

    def _avatars(self) -> set[int]:
        with self.store.cache() as db:
            return {row[0] for row in db.execute("SELECT owner_id FROM avatar")}

    def _card(
        self,
        entry: query.Entry,
        environment: query.Environment,
        avatars: set[int],
        fit: Fit | None = None,
    ) -> Card:
        item = entry.repository
        percent = entry.relative_growth()
        return Card(
            id=item.id,
            full_name=item.full_name,
            owner=item.owner,
            name=item.name,
            owner_id=item.owner_id,
            avatar=item.owner_id in avatars,
            description=item.description,
            language=item.language,
            topics=item.topics,
            stars=item.stars,
            forks=item.forks,
            license=item.license,
            archived=item.archived,
            fork=item.fork,
            unavailable=entry.unavailable,
            created_at=item.created_at,
            pushed_at=item.pushed_at,
            release_at=entry.release_at,
            first_seen=entry.first_seen,
            url=item.url,
            kind=entry.kind,
            ecosystems=entry.ecosystems,
            categories=sorted(entry.categories),
            saved=entry.saved,
            package=self._summary(entry, environment),
            growth7=entry.growth7[0] if entry.growth7 else None,
            growth30=entry.growth30[0] if entry.growth30 else None,
            growth_percent=None if percent is None else round(percent * 100, 1),
            fit=fit,
            decision=entry.decision,
            relevance=entry.verdict.label,
            evidence=entry.verdict.evidence,
            bot=entry.bot,
            trusted=entry.trusted,
            warnings=entry.warnings,
            notes=notes.for_repository(item.full_name),
        )

    def _enabled(self) -> set[str]:
        return {item.id for item in self.definitions.load()[0] if item.enabled}

    def _missing(self, filters: Filters) -> str | None:
        missing = sorted(set(filters.categories) - self._enabled())
        if not missing:
            gone = sorted(set(filters.specializations) - self.specializations().keys())
            if gone:
                return f"This search refers to a missing specialization: {', '.join(gone)}."
            return None
        return (
            "This collection refers to categories that are disabled or deleted: "
            + ", ".join(missing)
            + ". Edit its filters or restore the categories."
        )

    def _collection_entries(
        self,
        kind: str,
        filters: str | None,
        identity: str,
        entries: dict[int, query.Entry],
        environment: query.Environment,
        label: str = "trading",
    ) -> tuple[list[query.Entry], str | None]:
        if kind == "static":
            return [e for e in entries.values() if identity in e.collections], None
        saved = Filters.model_validate_json(filters or "{}")
        if problem := self._missing(saved):
            return [], problem  # Never silently broaden a saved search.
        population = [e for e in query.viewed(entries.values(), saved) if offered(e, label)]
        if not {"archived", "fork"} & set(saved.status):
            population = [e for e in population if referenced(e)]
        outcome = query.run(
            population,
            saved,
            environment=environment,
            newer=newer,
            facets=False,
            specializations=self.specializations(),
        )
        return outcome.entries, None

    def search(self, request: SearchRequest) -> SearchResponse:
        entries = self.entries()
        environment = self.environment(request.environment)
        population: list[query.Entry] = list(entries.values())
        smart: set[str] = set()
        problem: str | None = None
        tools = 0
        label = request.relevance
        match request.scope:
            case "saved":
                population = [e for e in population if e.saved]
            case "ids":
                population = [entries[i] for i in request.ids if i in entries]
            case "stars":
                with self.store.library() as db:
                    ids = [
                        row[0]
                        for row in db.execute(
                            "SELECT repository_id FROM star WHERE username=?", (request.reference,)
                        )
                    ]
                population = [entries[i] for i in ids if i in entries]
            case "collection":
                with self.store.library() as db:
                    row = db.execute(
                        "SELECT kind, filters FROM collection WHERE id=?", (request.reference,)
                    ).fetchone()
                if not row:
                    raise FinThesisError("This collection no longer exists.")
                if row[0] == "smart":
                    smart.add(request.reference)
                population, problem = self._collection_entries(
                    row[0], row[1], request.reference, entries, environment, label
                )
                if row[0] == "smart" and label == "trading" and not problem:
                    others, _ = self._collection_entries(
                        row[0], row[1], request.reference, entries, environment, "tool"
                    )
                    narrowed = query.run(
                        others,
                        request.filters,
                        environment=environment,
                        newer=newer,
                        facets=False,
                        specializations=self.specializations(),
                    )
                    tools = len(narrowed.entries)
            case "all":
                population = query.viewed([e for e in population if suggested(e)], request.filters)
                # Entries no enabled rule or library item refers to stay stored but
                # hidden, unless the reader asks for what rules usually leave out.
                if not {"archived", "fork"} & set(request.filters.status):
                    population = [e for e in population if referenced(e)]
                if label == "trading":
                    others = [e for e in population if e.verdict.label == "tool"]
                    narrowed = query.run(
                        others,
                        request.filters,
                        environment=environment,
                        newer=newer,
                        facets=False,
                        specializations=self.specializations(),
                    )
                    tools = len(narrowed.entries)
                population = [e for e in population if e.verdict.label == label]
        filters = request.filters
        # Bots show only in their own categories, in a search, or once trusted.
        everyone = population
        suggesting = request.scope in ("all", "collection") and not (
            filters.q or set(filters.categories) & set(safety.settings().bot_categories)
        )
        if request.scope == "collection" and request.reference not in smart:
            suggesting = False
        if suggesting:
            population = [e for e in population if not e.bot or e.trusted]
        # General tools are never ranked by fit.
        ranked = not (label == "tool" and request.scope in ("all", "collection"))
        if not ranked and filters.sort in (None, "fit"):
            filters = filters.model_copy(update={"sort": "relevance" if filters.q else "stars"})
        if gone := sorted(set(filters.specializations) - self.specializations().keys()):
            population, tools = [], 0
            problem = f"This search refers to a missing specialization: {', '.join(gone)}."
        outcome = query.run(
            population,
            filters,
            environment=environment,
            newer=newer,
            specializations=self.specializations(),
        )
        left_out = 0
        if suggesting and len(population) != len(everyone):
            # The category list still counts bots, so their categories stay reachable.
            all_of_them = query.run(
                everyone,
                filters,
                environment=environment,
                newer=newer,
                specializations=self.specializations(),
            )
            left_out = len(all_of_them.entries) - len(outcome.entries)
            for key in safety.settings().bot_categories:
                if key in all_of_them.facets.get("categories", {}):
                    outcome.facets["categories"][key] = all_of_them.facets["categories"][key]
        start = (request.page - 1) * request.page_size
        avatars = self._avatars()
        return SearchResponse(
            total=len(outcome.entries),
            page=request.page,
            page_size=request.page_size,
            sort=outcome.sort,
            results=[
                self._card(
                    entry, environment, avatars, outcome.fits.get(entry.id) if ranked else None
                )
                for entry in outcome.entries[start : start + request.page_size]
            ],
            facets=outcome.facets,
            problem=problem,
            tools=tools,
            bots_left_out=left_out,
        )

    def overview(self, environment: str = selection.STANDARD) -> Overview:
        entries = self.entries()
        shown = {key: entry for key, entry in entries.items() if offered(entry)}
        views, problem = self.definitions.load()
        counts: Counter[str] = Counter()
        for entry in shown.values():
            counts.update(entry.categories.keys())
        with self.store.cache() as db:
            states = {
                row[0]: (row[1], row[2], row[3])
                for row in db.execute("SELECT query, fetched_at, total, returned FROM query_state")
            }
        categories: list[CategorySummary] = []
        trading = self._trading()
        for view in views:
            enabled = view.model_copy(update={"enabled": True})
            wanted = plan([enabled], trading, everything=True)
            # A query shared with another category may run with a lower star floor.
            done = [
                state
                for item in wanted
                for text, state in states.items()
                if text.split(" stars:")[0].removesuffix(" fork:true")
                == item.text.split(" stars:")[0].removesuffix(" fork:true")
            ]
            categories.append(
                CategorySummary(
                    **view.model_dump(),
                    count=counts[view.id],
                    queries=len(plan([enabled], trading)),
                    limited=sum(1 for _, total, returned in done if total > returned),
                    refreshed_at=max((at for at, _, _ in done), default=None),
                )
            )
        summaries, unreadable = self._specialization_summaries(shown, categories)
        environment_record = self.environment(environment)
        with self.store.library() as db:
            rows = db.execute(
                "SELECT id, name, kind, filters, pinned FROM collection "
                "ORDER BY pinned DESC, name COLLATE NOCASE"
            ).fetchall()
            saved = db.execute("SELECT count(*) FROM bookmark").fetchone()[0]
            accounts = db.execute(
                "SELECT u.username, u.imported_at, count(s.repository_id), u.truncated "
                "FROM star_user u LEFT JOIN star s ON s.username=u.username GROUP BY u.username"
            ).fetchall()
            first_day = db.execute("SELECT min(day) FROM snapshot").fetchone()[0]
        collections: list[CollectionSummary] = []
        for identity, name, kind, filters, pinned in rows:
            members, broken = self._collection_entries(
                kind, filters, identity, entries, environment_record
            )
            collections.append(
                CollectionSummary(
                    id=identity,
                    name=name,
                    kind=kind,
                    pinned=bool(pinned),
                    count=len(members),
                    filters=Filters.model_validate_json(filters) if filters else None,
                    problem=broken,
                )
            )
        history = 0
        if first_day:
            history = (datetime.now(UTC).date() - datetime.fromisoformat(first_day).date()).days
        return Overview(
            repositories=sum(map(referenced, shown.values())),
            saved=saved,
            hidden=len(self.store.hidden()),
            categories=categories,
            collections=collections,
            stars=[
                StarAccount(username=u, imported_at=at, count=n, truncated=bool(t))
                for u, at, n, t in accounts
            ],
            sync=self.synchronizer.status(),
            history_days=history,
            emerging_since=emerging_since(datetime.now(UTC).date()).isoformat(),
            rules_problem=problem or self.relevance()[2],
            specializations=summaries,
            specializations_problem=unreadable,
        )

    def detail(self, identity: int, environment: str) -> RepositoryDetail:
        entry = self.entry(identity)
        target = self.environment(environment)
        with self.store.cache() as db:
            found_by = [
                row[0]
                for row in db.execute(
                    "SELECT query FROM provenance WHERE repository_id=? ORDER BY query", (identity,)
                )
            ]
            aliases = [
                row[0]
                for row in db.execute(
                    "SELECT full_name FROM alias WHERE repository_id=?", (identity,)
                )
            ]
        with self.store.library() as db:
            starred = [
                row[0]
                for row in db.execute(
                    "SELECT username FROM star WHERE repository_id=?", (identity,)
                )
            ]
        packages = [
            PackageDetail(
                distribution=item.distribution,
                status=item.status,
                evidence=item.evidence,
                summary=item.summary,
                latest=item.latest,
                state=query.distribution_state(item, target, newer)
                if item.status == "confirmed"
                else None,
                installed=target.installed.get(item.distribution),
                compatible=item.compatible.get(target.python),
                checked=item.checked,
                pypi_url=f"https://pypi.org/project/{item.distribution}/",
            )
            for item in entry.packages
        ]
        return RepositoryDetail(
            card=self._card(entry, target, self._avatars()),
            topics=entry.repository.topics,
            homepage=entry.repository.homepage,
            reasons=[
                Match(category=key, matched=value)
                for key, value in sorted(entry.categories.items())
            ],
            found_by=found_by,
            packages=sorted(packages, key=lambda p: (p.status != "confirmed", p.distribution)),
            packages_checked=entry.package_checked,
            collections=sorted(entry.collections),
            starred_by=starred,
            aliases=aliases,
            history=self.store.history(identity),
        )

    # On-demand documents

    def _document(self, identity: int, kind: str) -> tuple[float, str] | None:
        with self.store.cache() as db:
            return db.execute(
                "SELECT fetched_at, body FROM document WHERE repository_id=? AND kind=?",
                (identity, kind),
            ).fetchone()

    def readme(self, identity: int) -> Readme:
        self.entry(identity)
        cached = self._document(identity, "readme")
        if cached and time.time() - cached[0] < 7 * 86400:
            return Readme(html=cached[1], fetched_at=cached[0])
        try:
            body = self.github.readme(identity)
        except NotFound:
            body = ""
        except FinThesisError as exc:
            if cached:
                return Readme(html=cached[1], fetched_at=cached[0], stale=True, message=str(exc))
            raise
        at = time.time()
        with self.store.cache() as db:
            db.execute(
                "INSERT OR REPLACE INTO document VALUES (?, 'readme', ?, ?)", (identity, at, body)
            )
            self.store.prune(db)
        return Readme(html=body, fetched_at=at)

    def releases(self, identity: int) -> list[Release]:
        self.entry(identity)
        try:
            self.synchronizer.releases(identity)
        except FinThesisError:
            if not self._document(identity, "releases"):
                raise
        cached = self._document(identity, "releases")
        return [Release.model_validate(item) for item in json.loads(cached[1])] if cached else []

    def check_packages(self, identity: int) -> None:
        """Look up this one repository's distributions on PyPI."""
        entry = self.entry(identity)
        with self.store.cache() as db:
            aliases = [
                row[0]
                for row in db.execute(
                    "SELECT full_name FROM alias WHERE repository_id=?", (identity,)
                )
            ]
        try:
            readme = self.readme(identity).html
        except FinThesisError:
            readme = ""
        found = associations.verify(
            entry.repository,
            aliases=aliases,
            readme_html=readme,
            catalog=self.packages,
        )
        if not found:
            # Distinguish "no distribution" from "PyPI did not answer".
            probe = self.packages.metadata("pip")
            if probe.state not in ("fresh", "cached"):
                raise FinThesisError("PyPI cannot be reached. Package links were not checked.")
        at = time.time()
        with self.store.cache() as db:
            db.execute("DELETE FROM association WHERE repository_id=?", (identity,))
            db.executemany(
                "INSERT INTO association VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        identity,
                        item.distribution,
                        item.status,
                        item.evidence,
                        item.model_dump_json(),
                        at,
                    )
                    for item in found
                ],
            )
            db.execute("INSERT OR REPLACE INTO package_check VALUES (?, ?)", (identity, at))
            self.store.bump(db)

    def check_malicious(self, wanted: Sequence[osv.Wanted]) -> list[osv.Checked]:
        """Before an install is offered. Sends package names to OSV and nothing else."""
        return osv.check(wanted, self.osv_client)

    # Explicit remote actions

    def refresh(
        self, mode: Mode, categories: Sequence[str] = (), *, tools: bool = False
    ) -> SyncStatus:
        if mode == "categories" and not categories:
            raise FinThesisError("Select at least one category to refresh.")
        return self.synchronizer.start(mode, categories, tools=tools)

    def search_github(self, text: str, *, language: str, min_stars: int) -> GitHubResults:
        """One explicit page of GitHub search, added to the local catalogue."""
        expression = " ".join(text.split())
        if language:
            expression += f' language:"{language.replace(chr(34), "")}"'
        if min_stars:
            expression += f" stars:>={min_stars}"
        if not expression.strip() or len(expression) > 256:
            raise FinThesisError("Enter a GitHub search of up to 256 characters.")
        result = self.github.search(expression.strip(), sort="")
        self._store(result.repositories)
        return GitHubResults(
            ids=[item.id for item in result.repositories],
            total=result.total,
            limited=result.total > len(result.repositories) or result.incomplete,
        )

    def _store(self, repositories: Sequence[Repository]) -> None:
        self._ensure_classified()
        with self.store.cache() as db:
            self.store.upsert(db, repositories, at=time.time())
            self.store.bump(db)
            self.store.prune(db)
        self.classify(repositories)
        self.store.record_history(repositories)

    def login_status(self) -> LoginStatus:
        status = self.login.status()
        if status.state == "connected":
            for resource in ("search", "core"):
                remaining, reset = self.github.limits.get(resource, (None, 0.0))
                if reset > time.time():
                    setattr(status, resource + "_remaining", remaining)
        return status

    def login_avatar(self, *, fetch: bool = False) -> tuple[str, bytes] | None:
        """The signed-in account's picture. Only ``fetch`` asks GitHub for it."""
        owner = self.login.user_id
        if not owner:
            return None
        if (kept := self.avatar(owner)) or not fetch:
            return kept
        if image := self.github.avatar(owner):
            with self.store.cache() as db:
                db.execute("INSERT OR REPLACE INTO avatar VALUES (?, ?, ?)", (owner, *image))
        return image

    def import_stars(self, username: str) -> StarAccount:
        collected: list[Repository] = []
        more = False
        for page in range(1, STAR_PAGES + 1):
            found, more = self.github.starred(username, page)
            collected += found
            if not more:
                break
        self._store(collected)
        self.store.save_stars(username, collected, more)
        return StarAccount(
            username=username,
            imported_at=datetime.now(UTC).isoformat(timespec="seconds"),
            count=len(collected),
            truncated=more,
        )

    def add_repository(self, full_name: str) -> int:
        item = self.github.repository_named(full_name)
        self._store([item])
        return item.id

    def texts(self) -> list[tuple[int, str, str]]:
        """``(id, full name, stored text)`` of every repository not hidden."""
        with self.store.cache() as db:
            readmes: dict[int, str] = dict(
                db.execute("SELECT repository_id, body FROM document WHERE kind='readme'")
            )
        return [
            (
                identity,
                entry.repository.full_name,
                " ".join(
                    [
                        entry.repository.description or "",
                        entry.repository.homepage or "",
                        readmes.get(identity, ""),
                    ]
                ),
            )
            for identity, entry in self.entries().items()
            if entry.decision != "hidden"
        ]

    def hidden_names(self) -> set[str]:
        return {row[1].casefold() for row in self.store.hidden()}

    def avatar(self, owner: int) -> tuple[str, bytes] | None:
        with self.store.cache() as db:
            return db.execute("SELECT kind, body FROM avatar WHERE owner_id=?", (owner,)).fetchone()

    # Collections

    def create_collection(self, name: str, kind: str, filters: Filters | None) -> str:
        with self.store.library() as db:
            if db.execute("SELECT count(*) FROM collection").fetchone()[0] >= MAX_COLLECTIONS:
                raise FinThesisError(f"Keep at most {MAX_COLLECTIONS} collections.")
        if kind == "smart" and filters is None:
            raise FinThesisError("A smart collection needs filters.")
        if filters and (problem := self._missing(filters)):
            raise FinThesisError(problem)
        saved = filters.model_dump_json() if kind == "smart" and filters else None
        return self.store.create_collection(name, kind, saved)

    # The reader's decisions

    def decide(self, identity: int, decision: Decision | None, reason: Reason | None) -> None:
        if decision is None:
            self.store.undecide(identity)
            return
        item = self.entry(identity).repository
        if decision == "trading":
            self.store.keep(identity)
        self.store.decide(
            identity,
            decision,
            reason=reason if decision == "hidden" else None,
            name=item.full_name,
            description=item.description,
        )

    def hidden(self) -> list[Hidden]:
        """Read from the library, so the list survives a cleared cache and works offline."""
        entries = self.entries()
        return [
            Hidden(
                id=identity,
                name=entries[identity].repository.full_name if identity in entries else name,
                description=description,
                reason=reason,
                decided_at=at,
                cached=identity in entries,
            )
            for identity, name, description, reason, at in self.store.hidden()
        ]

    def trust(self, identity: int, trusted: bool) -> None:
        """Stop repeating the bot warning. It does not say the repository is safe."""
        name = self.entry(identity).repository.full_name if trusted else ""
        self.store.set_trusted(identity, trusted, name=name)

    # Discovery rules

    def preview(self, category: Category) -> RulePreview:
        entries = {key: entry for key, entry in self.entries().items() if suggested(entry)}
        rule = Rule(category)
        found = [
            (entry, reasons)
            for entry in entries.values()
            if (reasons := rule.evaluate(entry.subject)) is not None
        ]
        matches = [item for item in found if item[0].verdict.label == "trading"]
        tool_matches = sum(entry.verdict.label == "tool" for entry, _ in found)
        matches.sort(key=lambda item: (-item[0].repository.stars, item[0].id))
        names = {item.id: item.name for item in self.definitions.load()[0] if item.enabled}
        shared: Counter[str] = Counter()
        overlapping = 0
        for entry, _ in matches:
            others = [key for key in entry.categories if key != category.id and key in names]
            shared.update(others)
            overlapping += bool(others)
        overlaps = [
            Overlap(category=key, name=names[key], shared=n, share=round(n / len(matches), 3))
            for key, n in shared.most_common(8)
        ]
        warnings: list[str] = []
        if tool_matches:
            warnings.append(
                f"{tool_matches} general tools also match. They stay out of suggestions by default."
            )
        if not found:
            warnings.append("Nothing in the local catalogue matches yet. Refresh to search GitHub.")
        if len(entries) >= 50 and len(matches) / len(entries) > BROAD_SHARE:
            warnings.append("Very broad: these rules match much of the catalogue.")
        for item in overlaps[:3]:
            if len(matches) >= 10 and item.share >= HEAVY_OVERLAP:
                warnings.append(f"Heavy overlap: {item.share:.0%} is already in {item.name}.")
        return RulePreview(
            total=len(matches),
            catalogue=len(entries),
            unique=len(matches) - overlapping,
            sample=[
                PreviewMatch(
                    id=entry.id,
                    full_name=entry.repository.full_name,
                    stars=entry.repository.stars,
                    matched=reasons,
                )
                for entry, reasons in matches[:25]
            ],
            overlaps=overlaps,
            warnings=warnings,
        )
