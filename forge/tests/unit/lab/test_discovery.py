"""Discovery rules, catalogue, synchronization and library against fake providers."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.lab.discovery import associations, query
from forge.lab.discovery.definitions import (
    Category,
    Definitions,
    Rule,
    Subject,
    builtin,
    parse,
    serialize,
)
from forge.lab.discovery.github import GitHub, Offline, RateLimited, repository
from forge.lab.discovery.models import Filters, Repository
from forge.lab.discovery.relevance import Relevance, Verdict
from forge.lab.discovery.service import Discovery, SearchRequest
from forge.lab.discovery.store import today
from forge.lab.discovery.sync import TradingFirst, plan
from forge.lab.environments.package_index import PackageCatalog
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).parents[4]


def item(identity: int, name: str, **values: Any) -> dict[str, Any]:
    """One GitHub API repository object."""
    owner = values.pop("owner", "acme")
    return {
        "id": identity,
        "full_name": f"{owner}/{name}",
        "owner": {"id": 9000 + identity, "login": owner},
        "description": values.pop("description", None),
        "language": values.pop("language", "Python"),
        "topics": values.pop("topics", []),
        "stargazers_count": values.pop("stars", 100),
        "forks_count": values.pop("forks", 1),
        "license": {"spdx_id": values.pop("license", "MIT")},
        "created_at": values.pop("created_at", "2020-01-01T00:00:00Z"),
        "pushed_at": values.pop("pushed_at", "2024-01-01T00:00:00Z"),
        **values,
    }


def record(identity: int, name: str, **values: Any) -> Repository:
    result = repository(item(identity, name, **values))
    assert result
    return result


def category(identity: str, **values: Any) -> Category:
    return Category.model_validate({"id": identity, "name": identity.title(), **values})


class Fake:
    """A GitHub that answers searches by exact query expression."""

    def __init__(self) -> None:
        self.results: dict[str, list[dict[str, Any]]] = {}
        self.pages: list[tuple[str, int]] = []
        self.failures: dict[str, httpx.Response | Exception] = {}
        self.named: dict[int, dict[str, Any]] = {}
        self.readme = ""
        self.stars: list[dict[str, Any]] = []
        self.etags: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "avatars.githubusercontent.com":
            return httpx.Response(200, content=b"png", headers={"content-type": "image/png"})
        if path == "/search/repositories":
            text = request.url.params["q"]
            page = int(request.url.params["page"])
            self.pages.append((text, page))
            if text in self.failures:
                failure = self.failures[text]
                if isinstance(failure, Exception):
                    raise failure
                return failure
            found = self.results.get(text, [])
            etag = '"' + hashlib.sha256(json.dumps([text, found]).encode()).hexdigest() + '"'
            if request.headers.get("if-none-match") == etag:
                self.etags.append(text)
                return httpx.Response(304)
            headers = {"etag": etag}
            if page * 100 < len(found):
                headers["link"] = '<https://api.github.com/x>; rel="next"'
            return httpx.Response(
                200,
                headers=headers,
                json={"total_count": len(found), "items": found[(page - 1) * 100 : page * 100]},
            )
        if path.endswith("/readme"):
            return httpx.Response(200, text=self.readme)
        if path.endswith("/starred"):
            return httpx.Response(200, json=self.stars)
        if path.startswith("/repositories/") and path.count("/") == 2:
            found_item = self.named.get(int(path.rsplit("/", 1)[1]))
            return httpx.Response(200, json=found_item) if found_item else httpx.Response(404)
        if path.endswith("/releases"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)


def client(handler: Callable[[httpx.Request], httpx.Response]) -> Callable[[], httpx.Client]:
    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


RULES = """
schema_version = 1
[[categories]]
id = "books"
name = "Order books"
topics_any = ["order-book"]
[[categories]]
id = "forecast"
name = "Forecasting"
topics_any = ["forecasting"]
"""


@pytest.fixture
def fake() -> Fake:
    return Fake()


@pytest.fixture
def discovery(tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> Discovery:
    """Two small categories only, so every query is predictable.

    The trading filter and its searches are covered in test_trading_views.py.
    """
    rules, _ = parse(RULES)
    monkeypatch.setattr("forge.lab.discovery.definitions.builtin", lambda: tuple(rules))
    monkeypatch.setattr(Discovery, "_trading", lambda _: TradingFirst())
    monkeypatch.setattr(Relevance, "judge", lambda *_, **__: Verdict(label="trading"))
    return Discovery(
        ProjectPaths(ROOT, tmp_path / "data"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
        github=GitHub(client(fake.handle)),
        packages=PackageCatalog(
            tmp_path / "pypi", client_factory=client(lambda _: httpx.Response(404))
        ),
    )


def sync(discovery: Discovery, *categories: str) -> None:
    mode = "categories" if categories else "full"
    discovery.synchronizer.start(mode, categories, wait=True)


def names(discovery: Discovery, **filters: Any) -> list[str]:
    response = discovery.search(SearchRequest(filters=Filters(**filters)))
    return [card.name for card in response.results]


def age(discovery: Discovery) -> None:
    """Make every query due again."""
    with discovery.store.cache() as db:
        db.execute("UPDATE query_state SET fetched_at=0")


# Definitions and matching


def test_builtin_definitions_are_valid_and_grouped() -> None:
    categories = builtin()
    assert len({c.id for c in categories}) == len(categories) == 118
    assert all(c.description and c.group != "Custom" for c in categories)
    assert parse(serialize(categories))[0] == list(categories)


@pytest.mark.parametrize(
    "text, message",
    [
        ("schema_version = 2", "schema_version"),
        ('schema_version = 1\n[[categories]]\nid="a"\nname="A"', "at least one topic"),
        (
            'schema_version = 1\n[[categories]]\nid="a"\nname="A"\ntopics_any=["Bad Topic"]',
            "topics_any",
        ),
        (
            'schema_version = 1\n[[categories]]\nid="a"\nname="A"\ntopics_any=["x"]\nrun="rm"',
            "run",
        ),
        ("schema_version = 1\nimport = 'os'", "Unknown discovery setting"),
    ],
)
def test_invalid_definitions_explain_the_problem(text: str, message: str) -> None:
    with pytest.raises(FinThesisError, match=message):
        parse(text)


def test_topic_keyword_and_exclusion_semantics() -> None:
    rule = Rule(
        category(
            "micro",
            topics_any=["orderbook", "hft"],
            keywords_any=["bid ask spread"],
            excluded_topics=["awesome-list"],
            excluded_keywords=["tutorial"],
        )
    )

    def reasons(**values: Any) -> list[str] | None:
        return rule.evaluate(Subject(record(1, values.pop("name", "x"), **values)))

    assert reasons(topics=["hft"]) == ["topic: hft"]
    assert reasons(description="Bid-Ask  spread models") == ["keyword: bid ask spread"]
    assert reasons(description="rebid ask spreads") is None  # whole words only
    assert reasons(topics=["hft", "awesome-list"]) is None
    assert reasons(topics=["hft"], description="A tutorial") is None
    assert reasons(topics=["other"]) is None

    every = Rule(category("all", topics_all=["a", "b"]))
    assert every.evaluate(Subject(record(1, "x", topics=["a", "b"])))
    assert every.evaluate(Subject(record(1, "x", topics=["a"]))) is None
    context = Rule(category("c", topics_any=["tutorial"], context_topics=["finance"]))
    assert context.evaluate(Subject(record(1, "x", topics=["tutorial"]))) is None
    assert context.evaluate(Subject(record(1, "x", topics=["tutorial", "finance"])))


def test_repository_filters_apply_independently_and_unknown_does_not_match() -> None:
    def matches(rule: dict[str, Any], **values: Any) -> bool:
        compiled = Rule(category("c", topics_any=["t"], **rule))
        return compiled.evaluate(Subject(record(1, "x", topics=["t"], **values))) is not None

    assert matches({})
    assert not matches({"languages": ["Rust"]})
    assert not matches({"languages": ["Python"]}, language=None)
    assert not matches({"licenses": ["Apache-2.0"]})
    assert not matches({"min_stars": 101})
    assert not matches({"created_after": "2021-01-01"})
    assert not matches({"created_after": "2019-01-01"}, created_at=None)
    assert not matches({"pushed_within_days": 30})
    assert not matches({}, fork=True) and matches({"include_forks": True}, fork=True)
    assert not matches({}, archived=True) and matches({"include_archived": True}, archived=True)


def test_overrides_survive_builtin_upgrades_and_can_be_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = category("books", topics_any=["order-book"])
    monkeypatch.setattr("forge.lab.discovery.definitions.builtin", lambda: (original,))
    definitions = Definitions(tmp_path)
    definitions.save(original.model_copy(update={"name": "My books"}))
    upgraded = original.model_copy(update={"revision": 2, "topics_any": ["orderbook"]})
    monkeypatch.setattr("forge.lab.discovery.definitions.builtin", lambda: (upgraded,))
    (view,), problem = definitions.load()
    assert (view.name, view.origin, view.builtin_updated, problem) == (
        "My books",
        "override",
        True,
        None,
    )
    definitions.remove("books")
    assert definitions.load()[0][0].topics_any == ["orderbook"]


def test_unreadable_user_rules_are_reported_and_never_rewritten(tmp_path: Path) -> None:
    definitions = Definitions(tmp_path)
    definitions.path.write_text("not = [toml")
    views, problem = definitions.load()
    assert problem and len(views) == 118
    with pytest.raises(FinThesisError):
        definitions.set_enabled("statistics", False)
    assert definitions.path.read_text() == "not = [toml"


def test_import_does_not_replace_custom_rules_without_confirmation(tmp_path: Path) -> None:
    definitions = Definitions(tmp_path)
    definitions.save(category("mine", topics_any=["a"]))
    incoming = serialize([category("mine", topics_any=["b"])])
    with pytest.raises(FinThesisError, match="Confirm replacement"):
        definitions.import_rules(incoming, replace=False)
    definitions.import_rules(incoming, replace=True)
    assert parse(definitions.export())[0][0].topics_any == ["b"]


def test_planner_requests_shared_topics_once() -> None:
    queries = plan(
        [
            category("a", topics_any=["shared", "one"], min_stars=50),
            category("b", topics_any=["shared"], min_stars=10),
        ]
    )
    assert [q.text for q in queries] == ["topic:shared stars:>=10", "topic:one stars:>=50"]


# Catalogue


def test_overlap_is_stored_once_and_counted_as_unique(discovery: Discovery, fake: Fake) -> None:
    both = item(1, "both", topics=["order-book", "forecasting"], stars=50)
    fake.results["topic:order-book"] = [both, item(2, "books", topics=["order-book"], stars=60)]
    fake.results["topic:forecasting"] = [both, item(3, "cast", topics=["forecasting"], stars=40)]
    sync(discovery)

    assert names(discovery) == ["books", "both", "cast"]  # by stars, never summed
    assert names(discovery, categories=["books", "forecast"]) == ["books", "both", "cast"]
    assert names(discovery, categories=["books", "forecast"], category_mode="all") == ["both"]
    overview = discovery.overview()
    assert overview.repositories == 3
    assert {c.id: c.count for c in overview.categories} == {"books": 2, "forecast": 2}
    detail = discovery.detail(1, "standard")
    assert detail.card.stars == 50
    assert detail.found_by == ["topic:forecasting", "topic:order-book"]
    assert [r.category for r in detail.reasons] == ["books", "forecast"]


def test_disabling_a_category_keeps_referenced_repositories(
    discovery: Discovery, fake: Fake
) -> None:
    fake.results["topic:order-book"] = [
        item(1, "saved", topics=["order-book"]),
        item(2, "plain", topics=["order-book"]),
    ]
    sync(discovery)
    discovery.store.set_bookmark(1, True)
    discovery.definitions.set_enabled("books", False)
    assert names(discovery) == ["saved"]
    discovery.definitions.set_enabled("books", True)
    assert names(discovery) == ["saved", "plain"]  # nothing was deleted


def test_renames_and_transfers_keep_one_identity(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [item(1, "old", topics=["order-book"])]
    sync(discovery)
    discovery.store.set_bookmark(1, True)
    fake.results["topic:order-book"] = [item(1, "new", owner="other", topics=["order-book"])]
    age(discovery)
    sync(discovery)
    detail = discovery.detail(1, "standard")
    assert (detail.card.full_name, detail.aliases) == ("other/new", ["acme/old"])
    assert detail.card.saved and discovery.overview().repositories == 1


def test_pagination_is_bounded_and_reports_limited_coverage(
    discovery: Discovery, fake: Fake
) -> None:
    fake.results["topic:order-book"] = [
        item(i, f"r{i}", topics=["order-book"]) for i in range(1, 251)
    ]
    discovery.definitions.save(category("books", topics_any=["order-book"], search_pages=2))
    sync(discovery)
    assert [page for text, page in fake.pages if text == "topic:order-book"] == [1, 2]
    assert discovery.overview().repositories == 200
    books = next(c for c in discovery.overview().categories if c.id == "books")
    assert books.limited == 1


def test_sorting_is_stable_and_missing_values_sort_last(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [
        item(3, "c", topics=["order-book"], stars=5, pushed_at=None),
        item(2, "b", topics=["order-book"], stars=5, forks=9, description=None, language=None),
        item(1, "a", topics=["order-book"], stars=5, license="NOASSERTION"),
    ]
    sync(discovery)
    assert names(discovery) == ["a", "b", "c"]
    assert names(discovery, sort="updated")[-1] == "c"
    assert names(discovery, sort="forks")[0] == "b"
    assert names(discovery, languages=["Unknown"]) == ["b"]
    assert names(discovery, licenses=["Other"]) == ["a"]


def test_text_search_ranks_relevance_before_popularity(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [
        item(1, "popular", topics=["order-book"], stars=900, description="uses lob data"),
        item(2, "lob", topics=["order-book"], stars=10),
    ]
    sync(discovery)
    assert names(discovery, q="lob") == ["lob", "popular"]
    assert names(discovery, q="lob absent") == []


def test_growth_needs_history_and_can_be_negative(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [
        item(1, "up", topics=["order-book"], stars=120),
        item(2, "down", topics=["order-book"], stars=90),
        item(3, "tiny", topics=["order-book"], stars=2),
        item(4, "new", topics=["order-book"], stars=5000),
    ]
    sync(discovery)
    assert discovery.detail(1, "standard").card.growth7 is None
    earlier = (today() - timedelta(days=30)).isoformat()
    with discovery.store.library() as db:
        db.executemany(
            "INSERT INTO snapshot VALUES (?, ?, ?, 0)",
            [(1, earlier, 100), (2, earlier, 100), (3, earlier, 1)],
        )
        discovery.store.bump(db)
    cards = {c.name: c for c in discovery.search(SearchRequest()).results}
    assert (cards["up"].growth30, cards["down"].growth30, cards["new"].growth30) == (20, -10, None)
    assert cards["up"].growth7 is None  # no snapshot near seven days ago
    assert names(discovery, sort="trending30") == ["up", "tiny", "down", "new"]
    # One star to two is 100%, but below the 50-star baseline.
    assert cards["tiny"].growth_percent is None
    assert names(discovery, sort="growth")[:2] == ["up", "down"]


# Synchronization


def test_rate_limit_keeps_results_and_resumes(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [item(1, "kept", topics=["order-book"])]
    fake.failures["topic:forecasting"] = httpx.Response(
        403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "9999999999"}
    )
    sync(discovery)
    status = discovery.synchronizer.status()
    assert (status.state, status.done, status.retry_at) == ("rate_limited", 1, 9999999999)
    assert names(discovery) == ["kept"]
    del fake.failures["topic:forecasting"]
    discovery.github.limits.clear()
    fake.pages.clear()
    sync(discovery)
    assert fake.pages == [("topic:forecasting", 1)]  # the finished query is not repeated


def test_secondary_limit_honours_retry_after() -> None:
    github = GitHub(
        client(lambda _: httpx.Response(429, headers={"retry-after": "30"})), clock=lambda: 1000
    )
    with pytest.raises(RateLimited) as caught:
        github.search("x")
    assert caught.value.retry_at == 1030
    assert github.wait_seconds("search") == 30


def test_offline_and_partial_failures_never_erase(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [item(1, "kept", topics=["order-book"])]
    sync(discovery)
    age(discovery)
    fake.failures["topic:order-book"] = httpx.ConnectError("down")
    fake.failures["topic:forecasting"] = httpx.ConnectError("down")
    sync(discovery)
    assert discovery.synchronizer.status().state == "offline"
    assert names(discovery) == ["kept"]
    fake.failures = {"topic:order-book": httpx.Response(500)}
    sync(discovery)
    status = discovery.synchronizer.status()
    assert (status.state, status.failed) == ("partial", 1)
    assert names(discovery) == ["kept"]


def test_unchanged_results_use_conditional_requests(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [item(1, "kept", topics=["order-book"])]
    sync(discovery)
    age(discovery)
    sync(discovery)
    assert "topic:order-book" in fake.etags
    assert names(discovery) == ["kept"]


def test_automatic_refresh_waits_for_a_first_build(discovery: Discovery, fake: Fake) -> None:
    discovery.synchronizer.start("stale", wait=True)
    assert fake.pages == []
    sync(discovery)
    fake.pages.clear()
    discovery.synchronizer.start("stale", wait=True)  # fresh: nothing to do
    assert fake.pages == []


def test_network_errors_are_reported_as_offline() -> None:
    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(Offline):
        GitHub(client(down)).repository(1)


def test_redirects_cannot_leave_the_api() -> None:
    hosts: list[str] = []

    def redirect(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(301, headers={"location": "http://169.254.169.254/latest"})

    with pytest.raises(FinThesisError, match="outside its API"):
        GitHub(client(redirect)).repository(1)
    assert hosts == ["api.github.com"]


# Library


def test_bookmarks_and_collections_survive_a_cleared_cache(
    discovery: Discovery, fake: Fake
) -> None:
    fake.results["topic:order-book"] = [
        item(1, "saved", topics=["order-book"]),
        item(2, "member", topics=["order-book"]),
        item(3, "gone", topics=["order-book"]),
    ]
    sync(discovery)
    discovery.store.set_bookmark(1, True)
    collection = discovery.create_collection("Look at", "static", None)
    discovery.store.set_member(collection, 2, True)
    discovery.store.clear_cache()
    assert sorted(names(discovery)) == ["member", "saved"]
    assert discovery.overview().collections[0].count == 1
    discovery.store.set_member(collection, 2, False)
    discovery.store.set_bookmark(1, False)
    assert discovery.search(SearchRequest(scope="saved")).total == 0
    assert discovery.overview().collections[0].count == 0


def test_star_imports_stay_separate_from_bookmarks(discovery: Discovery, fake: Fake) -> None:
    fake.stars = [item(1, "starred"), item(2, "both")]
    discovery.import_stars("someone")
    discovery.store.set_bookmark(2, True)
    fake.stars = []
    discovery.import_stars("someone")  # unstarred on GitHub
    saved = discovery.search(SearchRequest(scope="saved"))
    assert [c.name for c in saved.results] == ["both"]
    assert discovery.search(SearchRequest(scope="stars", reference="someone")).total == 0
    with pytest.raises(FinThesisError):
        discovery.import_stars("../users")


def test_smart_collections_follow_the_catalogue_and_never_broaden(
    discovery: Discovery, fake: Fake
) -> None:
    fake.results["topic:order-book"] = [
        item(1, "rust", language="Rust", topics=["order-book"]),
        item(2, "python", topics=["order-book"]),
    ]
    sync(discovery)
    identity = discovery.create_collection(
        "Rust books", "smart", Filters(categories=["books"], languages=["Rust"])
    )
    request = SearchRequest(scope="collection", reference=identity)
    assert discovery.search(request).total == 1
    fake.results["topic:order-book"].append(
        item(3, "rust2", language="Rust", topics=["order-book"])
    )
    age(discovery)
    sync(discovery)
    assert discovery.search(request).total == 2
    copy = discovery.store.duplicate_collection(identity, "Copy")
    discovery.definitions.set_enabled("books", False)
    broken = discovery.search(request)
    assert broken.total == 0 and broken.problem and "books" in broken.problem
    discovery.store.update_collection(copy, filters=Filters(languages=["Rust"]).model_dump_json())
    repaired = next(c for c in discovery.overview().collections if c.id == copy)
    assert repaired.problem is None


def test_rule_preview_explains_matches_and_overlap(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [
        item(1, "both", topics=["order-book"]),
        item(2, "x", topics=["order-book"]),
    ]
    sync(discovery)
    preview = discovery.preview(category("mine", topics_any=["order-book"]))
    assert (preview.total, preview.unique) == (2, 0)
    assert preview.overlaps[0].category == "books" and preview.overlaps[0].share == 1
    assert preview.sample[0].matched == ["topic: order-book"]


# Package associations


def pypi(projects: dict[str, str], publisher: dict[str, str] | None = None) -> Any:
    """A PyPI whose projects declare the given repository URLs."""

    def handle(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        if parts[0] == "integrity":
            source = (publisher or {}).get(parts[1])
            if not source:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={
                    "attestation_bundles": [{"publisher": {"kind": "GitHub", "repository": source}}]
                },
            )
        name = parts[1]
        if name not in projects:
            return httpx.Response(404)
        wheel = {
            "filename": f"{name}-1.0-py3-none-any.whl",
            "packagetype": "bdist_wheel",
        }
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "info": {
                        "name": name,
                        "version": "1.0",
                        "project_urls": {"Source": projects[name]},
                    },
                    "releases": {"1.0": [wheel]},
                    "urls": [wheel],
                }
            ),
            headers={"content-type": "application/json"},
        )

    return handle


def test_association_requires_two_sided_evidence(tmp_path: Path) -> None:
    mine = "https://github.com/acme/tool"
    catalog = PackageCatalog(
        tmp_path,
        client_factory=client(
            pypi(
                {
                    "tool": "https://github.com/someone/else",  # same name, other project
                    "tool-core": mine + ".git",  # linked and documented
                    "squatter": mine,  # claims the repository; nothing confirms it
                    "attested": "https://example.org",
                    "numpy": "https://github.com/numpy/numpy",  # a documented dependency
                },
                {"attested": "Acme/Tool"},
            )
        ),
    )
    readme = "<pre>pip install <span>tool-core</span> numpy\nuv add attested</pre>"
    found = {
        a.distribution: a.status
        for a in associations.verify(
            record(1, "tool"), aliases=[], readme_html=readme, catalog=catalog
        )
    }
    assert found == {"tool": "unverified", "tool-core": "confirmed", "attested": "confirmed"}
    squat = associations.verify(
        record(2, "squatter", owner="acme"), aliases=["acme/tool"], readme_html="", catalog=catalog
    )
    assert [(a.distribution, a.status) for a in squat] == [("squatter", "unverified")]


def test_install_commands_are_read_from_adjacent_blocks() -> None:
    page = "<p>Setup</p><pre><span>pip</span> install one</pre><p>done</p><p>uv add two</p>"
    assert associations.installed_names(page) == ["one", "two"]


def test_installable_state_follows_the_environment() -> None:
    def state(**values: Any) -> str:
        package = associations.Association(
            distribution="polars", status="confirmed", evidence="", **values
        )
        environment = query.Environment(
            "e", "e", "3.13", {"polars": "1.0", "ruff": "1.0"}, {"ruff"}
        )
        return query.distribution_state(package, environment, lambda a, b: a > b)

    assert state(compatible={"3.13": "2.0"}, checked=True) == "update"
    assert state(compatible={"3.13": "1.0"}, checked=True) == "installed"
    managed = associations.Association(distribution="ruff", status="confirmed", evidence="")
    environment = query.Environment("e", "e", "3.13", {}, {"ruff"})
    assert query.distribution_state(managed, environment, lambda a, b: False) == "managed"
    other = query.Environment("e", "e", "3.13", {}, set())
    assert query.distribution_state(managed, other, lambda a, b: False) == "unknown"
    checked = managed.model_copy(update={"checked": True})
    assert query.distribution_state(checked, other, lambda a, b: False) == "incompatible"


def test_package_lookup_is_on_demand_and_recorded(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [item(1, "tool", topics=["order-book"])]
    sync(discovery)
    assert discovery.detail(1, "standard").card.package.state == "unchecked"
    with pytest.raises(FinThesisError, match="PyPI cannot be reached"):
        discovery.check_packages(1)
    assert discovery.detail(1, "standard").card.package.state == "unchecked"
