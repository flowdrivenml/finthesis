"""Suggestion views show trading projects only, and refreshes look for them first."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from forge.lab.discovery.definitions import builtin
from forge.lab.discovery.github import GitHub
from forge.lab.discovery.models import Filters
from forge.lab.discovery.service import Discovery, SearchRequest
from forge.lab.environments.package_index import PackageCatalog
from forge.shared.paths import ProjectPaths

from .test_discovery import ROOT, Fake, client, fake, item

__all__ = ["fake"]


@pytest.fixture
def discovery(tmp_path: Path, fake: Fake) -> Discovery:
    return Discovery(
        ProjectPaths(ROOT, tmp_path / "data"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
        github=GitHub(client(fake.handle)),
        packages=PackageCatalog(tmp_path / "pypi"),
    )


# One trading project, one general tool and one unrelated project.
TRADING, TOOL, UNRELATED = 1, 2, 3


@pytest.fixture
def stored(discovery: Discovery, fake: Fake) -> Discovery:
    fake.stars = [
        item(TRADING, "maker", topics=["market-making", "machine-learning"], stars=1900),
        item(TOOL, "learner", topics=["machine-learning"], stars=50_000),
        item(UNRELATED, "auditor", topics=["risk-management"], stars=70_000),
    ]
    discovery.import_stars("reader")
    return discovery


def shown(discovery: Discovery, **request: Any) -> list[str]:
    return [card.name for card in discovery.search(SearchRequest(**request)).results]


def test_suggestion_views_and_counts_hold_trading_only(stored: Discovery) -> None:
    smart = stored.create_collection("ML", "smart", Filters(categories=["machine-learning"]))
    for filters in (
        Filters(),
        Filters(categories=["machine-learning"]),
        Filters(categories=["risk-management"]),
        Filters(specializations=["financial-ml-engineer"]),
        Filters(sort="trending30"),
    ):
        names = shown(stored, filters=filters)
        assert not {"learner", "auditor"} & set(names), (filters, names)
    assert shown(stored, scope="collection", reference=smart) == ["maker"]

    overview = stored.overview()
    counts = {c.id: c.count for c in overview.categories}
    assert (overview.repositories, counts["machine-learning"], counts["risk-management"]) == (
        1,
        1,
        0,
    )
    assert [c.count for c in overview.collections] == [1]
    specialization = next(s for s in overview.specializations if s.id == "financial-ml-engineer")
    assert specialization.count == 1
    assert stored.search(SearchRequest()).facets["categories"]["machine-learning"] == 1


def test_general_tools_are_counted_and_asked_for_separately(stored: Discovery) -> None:
    filters = Filters(specializations=["financial-ml-engineer"])
    response = stored.search(SearchRequest(filters=filters))
    assert (response.total, response.tools, response.sort) == (1, 1, "fit")
    assert response.results[0].fit

    tools = stored.search(SearchRequest(filters=filters, relevance="tool"))
    assert [card.name for card in tools.results] == ["learner"]
    assert (tools.sort, tools.results[0].fit) == ("stars", None)
    assert tools.results[0].relevance == "tool"


def test_the_reader_own_lists_are_not_filtered(stored: Discovery) -> None:
    static = stored.create_collection("Mine", "static", None)
    stored.store.set_member(static, TOOL, True)
    stored.store.set_bookmark(UNRELATED, True)
    assert shown(stored, scope="saved") == ["auditor"]
    assert shown(stored, scope="collection", reference=static) == ["learner"]
    assert set(shown(stored, scope="stars", reference="reader")) == {"maker", "learner", "auditor"}
    assert set(shown(stored, scope="ids", ids=[TOOL, UNRELATED])) == {"learner", "auditor"}


def test_a_tag_overrides_the_filter(stored: Discovery) -> None:
    stored.decide(UNRELATED, "trading", None)
    assert shown(stored) == ["auditor", "maker"]
    [card, _] = stored.search(SearchRequest()).results
    assert card.evidence == ["marked as trading by you"]


def test_changed_rules_apply_without_contacting_github(stored: Discovery, fake: Fake) -> None:
    assert shown(stored) == ["maker"]
    fake.pages.clear()
    (stored.store.data / "relevance.toml").write_text(
        'schema_version = 1\nstrong_topics = ["machine-learning"]\n'
    )
    assert shown(stored) == ["learner", "maker"]
    assert not fake.pages


def test_rule_previews_leave_general_tools_out(stored: Discovery) -> None:
    rule = next(c for c in builtin() if c.id == "machine-learning")
    preview = stored.preview(rule.model_copy(update={"min_stars": 0}))
    assert [match.full_name for match in preview.sample] == ["acme/maker"]
    assert any("1 general tools" in warning for warning in preview.warnings)
