"""Prediction markets, and what protects the reader from trading bots."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from forge.lab.discovery import osv, relevance, safety, specializations
from forge.lab.discovery.definitions import builtin
from forge.lab.discovery.service import Discovery, SearchRequest
from forge.lab.discovery.sync import TradingFirst, plan
from forge.shared.paths import ProjectPaths

from .test_discovery import names, record
from .test_relevance import judge

GROUP = [c for c in builtin() if c.group == "Prediction markets"]


def test_the_group_is_quiet_until_needed() -> None:
    assert len(GROUP) == 6
    for category in GROUP:
        assert category.on_demand and category.min_stars == 5
        assert {"awesome", "awesome-list"} <= set(category.excluded_topics)
    general = frozenset(relevance.builtin().general_categories)
    trading = TradingFirst(general, ("trading",), 1, ("trading",), 10)
    ordinary = [c for c in builtin() if not c.on_demand]
    without = [c for c in ordinary if c.group != "Prediction markets"]
    assert plan(ordinary, trading, discover=True) == plan(without, trading, discover=True)


def test_the_specialization_offers_bots_only_as_a_link() -> None:
    found = next(s for s in specializations.builtin() if s.id == "prediction-market-developer")
    assert found.group == "Strategies and simulation"
    assert found.categories("core") == [
        "prediction-market-data",
        "prediction-market-apis",
        "prediction-markets",
    ]
    assert found.categories("supporting") == ["event-forecasting", "market-making", "arbitrage"]
    assert found.categories("foundation") == ["betting-exchanges"]
    assert "prediction-market-bots" not in found.categories()
    assert [(x.name, x.categories) for x in found.links] == [("Bots", ["prediction-market-bots"])]


@pytest.mark.parametrize(
    "name, description, topics",
    [
        ("odds", "Client for a betting exchange", []),
        ("flumine", "Trading framework", ["betfair", "gambling"]),
        ("pm", "Prediction market data", ["polymarket-data"]),
    ],
)
def test_event_markets_are_trading(name: str, description: str, topics: list[str]) -> None:
    assert judge(name, description, topics).label == "trading"


@pytest.mark.parametrize(
    "name, description, topics",
    [
        ("spin", "Online casino games with a betting exchange theme", ["casino"]),
        ("draws", "Lottery number predictor", ["lottery", "probabilistic-forecasting"]),
        ("tips", "Football tipster site", ["tipster"]),
        ("stats", "Sports statistics and match prediction", ["kelly-criterion"]),
        ("mesh", "Polygon triangulation for geometry", ["polygon"]),
        ("nft", "NFT minting website on Polygon", ["polygon", "nft"]),
        ("weather", "Probabilistic forecasting of rainfall", ["probabilistic-forecasting"]),
        ("sizing", "Kelly criterion calculator", ["kelly-criterion"]),
    ],
)
def test_gambling_geometry_and_plain_forecasting_are_not(
    name: str, description: str, topics: list[str]
) -> None:
    assert judge(name, description, topics).label != "trading"


def test_signs_quote_their_evidence_and_skip_ordinary_finance() -> None:
    bot = record(
        1,
        "x-bot",
        description="Guaranteed profit bot. Enter your private key to start.",
    )
    found = {s.sign: s.evidence for s in safety.signs(bot, "PRIVATE_KEY=abc in .env")}
    assert set(found) == {
        "Asks for a private key or seed phrase",
        "Setup puts wallet keys in a .env file",
        "Promises profit",
    }
    assert "Guaranteed profit" in found["Promises profit"]
    calm = record(2, "y", description="Uses the risk-free rate. Never share your data.")
    assert safety.signs(calm) == []
    now = datetime(2026, 6, 1, tzinfo=UTC)
    young = record(3, "z", created_at=(now - timedelta(days=10)).isoformat(), stargazers_count=900)
    assert [s.sign for s in safety.signs(young, now=now)] == ["Very new repository with many stars"]


def test_near_identical_needs_two_owners() -> None:
    text = "A polymarket trading bot that copies the best wallets automatically"
    one, two = record(1, "a", description=text), record(2, "b", description=text)
    assert safety.identical([one, two]) == {}
    other = two.model_copy(update={"owner": "someone-else", "full_name": "someone-else/b"})
    assert set(safety.identical([one, other])) == {1, 2}


# Suggestions, ranking and trust


@pytest.fixture
def market(tmp_path: Path) -> Discovery:
    """The real rules over made-up repositories. Nothing is requested."""
    found = [
        record(1, "quiet-client", topics=["polymarket-api"], stars=10),
        record(
            2, "loud-bot", topics=["polymarket-bot"], stars=9000, pushed_at="2025-01-01T00:00:00Z"
        ),
        record(
            3, "fresh-bot", topics=["polymarket-bot"], stars=6, pushed_at="2026-05-01T00:00:00Z"
        ),
        record(
            4,
            "site-clone",
            topics=["polymarket"],
            stars=5000,
            description="Polymarket clone script",
        ),
    ]
    discovery = Discovery(
        ProjectPaths(tmp_path, tmp_path / "root"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
    )
    discovery._store(found)  # pyright: ignore[reportPrivateUsage]
    return discovery


def test_bots_stay_out_of_suggestions_and_stars_do_not_rank_them(market: Discovery) -> None:
    assert names(market) == ["quiet-client", "site-clone"]
    for sort in ("stars", "forks", "fit", "growth"):
        assert not {"loud-bot", "fresh-bot"} & set(
            names(market, specializations=["prediction-market-developer"], sort=sort)
        )
    for sort in ("stars", "forks", "trending30"):
        assert names(market, categories=["prediction-market-bots"], sort=sort) == [
            "fresh-bot",
            "loud-bot",
        ]
    assert names(market, q="loud") == ["loud-bot"], "Direct search still finds it."


def test_clones_rank_below_tools(market: Discovery) -> None:
    assert names(market, categories=["prediction-markets", "prediction-market-apis"]) == [
        "quiet-client",
        "site-clone",
    ]


def test_trust_is_remembered_and_reversible(market: Discovery) -> None:
    market.trust(2, True)
    assert "loud-bot" in names(market)
    card = next(c for c in market.search(SearchRequest()).results if c.id == 2)
    assert card.bot and card.trusted
    market.store.clear_cache()
    assert market.store.trusted() == {2}
    market.store.set_trusted(2, False, name="")
    assert market.store.trusted() == set()


# Malicious packages


def osv_reply(request: httpx.Request) -> httpx.Response:
    name = json.loads(request.content)["package"]["name"]
    if name == "down":
        return httpx.Response(503)
    affected = {
        "evil": {"ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}]}]},
        "hijacked": {"versions": ["2.0.1"]},
    }
    if name not in affected:
        return httpx.Response(200, json={"vulns": [{"id": "GHSA-not-malware"}]})
    entry = {"package": {"ecosystem": "PyPI", "name": name}, **affected[name]}
    return httpx.Response(200, json={"vulns": [{"id": "MAL-0000-1", "affected": [entry]}]})


def test_known_malicious_packages_are_blocked_and_failures_are_said() -> None:
    def factory() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(osv_reply))

    wanted = [
        osv.Wanted(distribution="Evil"),
        osv.Wanted(distribution="hijacked", version="2.0.1"),
        osv.Wanted(distribution="hijacked", version="2.0.0"),
        osv.Wanted(distribution="requests"),
        osv.Wanted(distribution="down"),
    ]
    found = osv.check(wanted, factory)
    assert [c.state for c in found] == [
        "blocked",
        "blocked",
        "no-report",
        "no-report",
        "unavailable",
    ]
    assert found[0].reports == ["https://osv.dev/vulnerability/MAL-0000-1"]
