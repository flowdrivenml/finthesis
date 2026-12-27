"""Specializations: definitions, explained fit, follow-driven synchronization."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.lab.discovery import query, specializations
from forge.lab.discovery.definitions import Rule, Subject, builtin
from forge.lab.discovery.github import GitHub
from forge.lab.discovery.models import Filters, Repository
from forge.lab.discovery.service import Discovery, SearchRequest
from forge.lab.discovery.sync import REQUEST_BUDGET, plan
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]
DAY = 86400.0


class Remote:
    def __init__(self) -> None:
        self.now = 1_900_000_000.0
        self.asked: list[str] = []
        self.gate = threading.Event()
        self.gate.set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.gate.wait(5)
        self.asked.append(request.url.params.get("q", ""))
        return httpx.Response(200, json={"total_count": 0, "items": []})

    def take(self) -> list[str]:
        asked, self.asked = self.asked, []
        return asked


@pytest.fixture
def remote() -> Remote:
    return Remote()


@pytest.fixture
def discovery(tmp_path: Path, remote: Remote) -> Discovery:
    def factory() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(remote))

    result = Discovery(
        ProjectPaths(ROOT, tmp_path / "data"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
        github=GitHub(factory, clock=lambda: remote.now),
    )
    result.synchronizer.clock = lambda: remote.now
    return result


def repository(identity: int, name: str, **values: Any) -> Repository:
    owner = values.pop("owner", f"owner{identity}")
    return Repository(
        id=identity, full_name=f"{owner}/{name}", owner=owner, owner_id=1, name=name, **values
    )


def ranked(repositories: list[Repository], *chosen: str) -> query.Outcome:
    known = {item.id: item for item in specializations.builtin()}
    rules = [Rule(item) for item in builtin()]
    entries: list[query.Entry] = []
    for item in repositories:
        subject = Subject(item)
        entry = query.Entry(item, subject, "2026-01-01", "unknown", [])
        entry.categories = {
            rule.category.id: reasons
            for rule in rules
            if (reasons := rule.evaluate(subject)) is not None
        }
        entries.append(entry)
    return query.run(entries, Filters(specializations=list(chosen)), specializations=known)


MICRO = "market-microstructure-developer"


def test_definitions_only_use_known_categories_and_relations() -> None:
    items = specializations.builtin()
    categories = {item.id for item in builtin()}
    names = {item.id for item in items}
    assert len(items) == len(names) == 23
    assert len({item.group for item in items}) == 6
    for item in items:
        assert set(item.categories()) <= categories, item.id
        assert set(item.related) <= names - {item.id}, item.id
    used = {c for item in items for c in item.categories()}
    # A category offered beside a specialization, such as bots, is reachable too.
    used |= {c for item in items for link in item.links for c in link.categories}
    assert {item.id for item in builtin() if item.on_demand} <= used


def test_specializations_stay_distinct() -> None:
    items = [(i.id, set(i.categories("core", "supporting"))) for i in specializations.builtin()]
    for index, (first, a) in enumerate(items):
        for second, b in items[index + 1 :]:
            assert len(a & b) / len(a | b) <= 0.5, (first, second)


@pytest.mark.parametrize(
    "text, message",
    [
        ("schema_version = 2", "schema_version"),
        ("schema_version = 1\nrun = 1", "Unknown specialization setting"),
        (
            "schema_version = 1\n[[specializations]]\nid='a'\nname='A'\nlabel='A'\ngroup='G'\n"
            "summary=''\nsections=[{name='S',role='supporting',categories=['x']}]",
            "at least one core section",
        ),
    ],
)
def test_invalid_specializations_explain_the_problem(text: str, message: str) -> None:
    with pytest.raises(FinThesisError, match=message):
        specializations.parse(text)


def test_an_unreadable_user_file_keeps_the_builtins(tmp_path: Path) -> None:
    (tmp_path / "specializations.toml").write_text("not = [toml")
    items, problem = specializations.load(tmp_path)
    assert len(items) == 23 and problem and "Built-in specializations" in problem


def test_core_matches_outrank_popular_supporting_ones() -> None:
    outcome = ranked(
        [
            repository(1, "popular", topics=["market-making"], stars=5000, language="Rust"),
            repository(2, "other", topics=["order-book"], stars=2600, language="Java"),
            repository(3, "small", topics=["order-book"], stars=287, language="C++"),
            repository(4, "unrelated", topics=["dataframe"], stars=9000),
        ],
        MICRO,
    )
    assert outcome.sort == "fit"
    assert [e.repository.name for e in outcome.entries] == ["small", "other", "popular"]
    fit = outcome.fits[3]
    assert (fit.role, fit.section, fit.signal, fit.matched, fit.language) == (
        "core",
        "Order books",
        "topic",
        "order-book",
        True,
    )


def test_topics_outrank_names_and_names_outrank_descriptions() -> None:
    outcome = ranked(
        [
            repository(1, "x", description="Limit order book tools", stars=900, language="Rust"),
            repository(2, "limit-order-book", stars=50, language="Rust"),
            repository(3, "y", topics=["order-book"], stars=20, language="Rust"),
        ],
        MICRO,
    )
    assert [e.id for e in outcome.entries] == [3, 2, 1]


def test_one_owner_cannot_fill_the_top_of_a_role() -> None:
    items = [
        repository(n, f"api{n}", owner="vendor", topics=["order-book"], stars=900 - n)
        for n in range(1, 5)
    ]
    items.append(repository(9, "independent", topics=["order-book"], stars=10))
    items.append(repository(10, "maker", topics=["market-making"], stars=5000))
    assert [e.id for e in ranked(items, MICRO).entries] == [1, 2, 9, 3, 4, 10]


def test_several_specializations_use_the_strongest_fit() -> None:
    item = repository(1, "maker", topics=["market-making"], stars=100)
    outcome = ranked([item], MICRO, "hft-developer")
    assert len(outcome.entries) == 1 and outcome.fits[1].role == "supporting"


def test_corrected_rules() -> None:
    rules = {item.id: Rule(item) for item in builtin()}
    hardware = Subject(repository(1, "feed", topics=["fpga", "hls", "low-latency"], stars=300))
    kitchen = Subject(repository(2, "a", description="Order flow for restaurants", stars=90))
    assert rules["low-latency"].evaluate(hardware) is not None
    assert rules["market-microstructure"].evaluate(kitchen) is None


def test_following_adds_searches_without_contacting_github(
    discovery: Discovery, remote: Remote
) -> None:
    sync = discovery.synchronizer
    sync.start("full", wait=True)
    base = remote.take()
    assert len(base) <= REQUEST_BUDGET
    assert not any("mql5" in text for text in base)
    before = {s.id: s for s in discovery.overview().specializations}["retail-trading-developer"]
    assert not before.following and before.extra_requests > 0 and before.refreshed_at is None

    discovery.follow("retail-trading-developer", True)
    assert remote.take() == []
    after = {s.id: s for s in discovery.overview().specializations}["retail-trading-developer"]
    assert after.following and after.extra_requests == 0

    sync.start("stale", wait=True)
    asked = remote.take()
    assert any("mql5" in text for text in asked)
    assert not set(asked) & set(base)  # Fresh searches are not repeated.
    with pytest.raises(FinThesisError):
        discovery.follow("missing", True)


def test_refreshing_one_category_does_not_postpone_the_others(
    discovery: Discovery, remote: Remote
) -> None:
    sync = discovery.synchronizer
    sync.start("full", wait=True)
    first = set(remote.take())
    remote.now += DAY * 0.9
    sync.start("categories", ["low-latency"], wait=True)
    recent = set(remote.take())
    assert first & recent
    remote.now += DAY * 0.2
    sync.start("stale", wait=True)
    assert set(remote.take()) == first - recent


def test_a_request_during_a_refresh_is_queued(discovery: Discovery, remote: Remote) -> None:
    sync = discovery.synchronizer
    remote.gate.clear()
    sync.start("categories", ["low-latency"])
    status = sync.start("categories", ["portfolio-optimization"])
    assert status.state == "running" and status.queued == 1
    remote.gate.set()
    assert sync.thread
    sync.thread.join(10)
    assert any("portfolio" in text for text in remote.take())
    assert sync.status().state == "complete" and sync.status().queued == 0


def test_cancelling_drops_queued_requests(discovery: Discovery, remote: Remote) -> None:
    sync = discovery.synchronizer
    remote.gate.clear()
    sync.start("categories", ["low-latency"])
    sync.start("categories", ["portfolio-optimization"])
    sync.stop()
    remote.gate.set()
    assert sync.thread
    sync.thread.join(10)
    assert not any("portfolio" in text for text in remote.take())
    assert sync.status().state == "cancelled"
    sync.start("categories", ["portfolio-optimization"], wait=True)
    assert remote.take()


def test_context_categories_search_every_topic() -> None:
    texts = [q.text for q in plan([item for item in builtin() if item.id == "educational"])]
    for topic in ("tutorial", "course", "book", "education"):
        assert any(text.startswith(f"topic:{topic} ") for text in texts)


def test_search_reports_fit_and_missing_specializations(discovery: Discovery) -> None:
    discovery._store(  # pyright: ignore[reportPrivateUsage]
        [repository(1, "book", topics=["order-book"], stars=100, language="Rust")]
    )
    found = discovery.search(SearchRequest(filters=Filters(specializations=[MICRO])))
    assert found.sort == "fit" and found.results[0].fit
    assert found.results[0].fit.section == "Order books"
    broken = discovery.search(SearchRequest(filters=Filters(specializations=["gone"])))
    assert broken.total == 0 and broken.problem and "gone" in broken.problem


def test_following_survives_a_cleared_cache(discovery: Discovery) -> None:
    discovery.follow(MICRO, True)
    discovery.store.clear_cache()
    assert discovery.store.following() == [MICRO]
    discovery.follow(MICRO, False)
    assert discovery.store.following() == []
