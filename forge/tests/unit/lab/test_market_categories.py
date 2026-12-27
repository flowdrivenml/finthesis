"""The market categories: reachable, quiet until needed, and held to trading evidence."""

from __future__ import annotations

import pytest

from forge.lab.discovery import relevance, specializations
from forge.lab.discovery.definitions import Rule, Subject, builtin
from forge.lab.discovery.sync import TradingFirst, plan

from .test_discovery import record
from .test_relevance import judge

GROUPS = {
    "Terminals and workspaces": 6,
    "AI for markets": 5,
    "Market research": 8,
    "Markets and instruments": 6,
    "Strategies and evaluation": 8,
}
ADDED = [item for item in builtin() if item.group in GROUPS]


def test_every_market_category_is_valid_and_used() -> None:
    assert {g: sum(c.group == g for c in ADDED) for g in GROUPS} == GROUPS
    used = {key for item in specializations.builtin() for key in item.categories()}
    for item in ADDED:
        assert item.on_demand and item.min_stars == 10, item.id
        assert {"awesome", "awesome-list"} <= set(item.excluded_topics), item.id
        assert item.id in used, item.id


def test_nobody_searches_them_without_following() -> None:
    general = frozenset(relevance.builtin().general_categories)
    trading = TradingFirst(general, ("trading",), 1, ("trading",), 10)
    ordinary = [c for c in builtin() if not c.on_demand]
    without = [c for c in ordinary if c.group not in GROUPS]
    assert plan(ordinary, trading, discover=True) == plan(without, trading, discover=True)


@pytest.mark.parametrize(
    "name, description, topics",
    [
        ("reader", "An RSS reader for news", ["rss", "news"]),
        ("headlines", "Financial news in one place", ["financial-news"]),
        ("mood", "Sentiment of tweets", ["twitter-sentiment-analysis", "social-media"]),
        ("bus", "An event-driven microservice framework", ["event-driven"]),
        ("filer", "Reads XBRL documents", ["xbrl"]),
        ("arbiter", "A bus arbiter", ["arbitrage"]),
    ],
)
def test_general_software_is_not_trading(name: str, description: str, topics: list[str]) -> None:
    assert judge(name, description, topics).label != "trading"


def test_blocked_terms_override_the_clear_topics() -> None:
    assert judge(topics=["trading-simulator", "game"]).label == "unrelated"
    assert judge(topics=["portfolio-tracker", "personal-finance"]).label == "unrelated"
    assert judge(topics=["stock-screener"]).label == "trading"


@pytest.mark.parametrize(
    "description", ["Budgeting and portfolio tracker", "Tax reports portfolio tracker"]
)
def test_money_management_apps_are_not_portfolio_trackers(description: str) -> None:
    rule = Rule(next(c for c in builtin() if c.id == "portfolio-trackers"))
    subject = Subject(record(1, "money", description=description, topics=["portfolio-tracker"]))
    assert rule.evaluate(subject) is None
