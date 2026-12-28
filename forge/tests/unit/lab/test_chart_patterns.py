"""The Chart patterns category, repositories named by a category, and project notes."""

from __future__ import annotations

from pathlib import Path

import pytest

from forge.lab.discovery import notes
from forge.lab.discovery.definitions import NAMED, builtin
from forge.lab.discovery.service import Discovery
from forge.lab.discovery.sync import plan
from forge.shared.paths import ProjectPaths

from .test_discovery import names, record

CATEGORY = next(c for c in builtin() if c.id == "chart-patterns")


def library(tmp_path: Path) -> Discovery:
    """The real rules over made-up repositories. Nothing is requested."""
    found = [
        record(1, "trendln", full_name="GregoryMorse/trendln", stars=2, description="Lines"),
        record(
            2,
            "smart-money-concepts",
            full_name="joshyattridge/smart-money-concepts",
            stars=1,
            description="A package",
        ),
        record(3, "candle-finder", stars=80, description="Candlestick patterns detector"),
        record(4, "paid", stars=900, description="Chart patterns signals on Telegram"),
        record(5, "robot", stars=900, description="Smart money concepts trading bot"),
        record(6, "seller-list", stars=30, description="Sales with trend lines"),
        record(7, "tiny", stars=3, description="Candlestick patterns detector"),
        record(8, "indicators", topics=["technical-indicators"], stars=90, description="Ratios"),
        record(
            9,
            "both",
            topics=["technical-indicators"],
            stars=90,
            description="Candlestick patterns",
        ),
        record(10, "PatternPy", full_name="keithorange/PatternPy", stars=5),
        record(
            11, "PatternPy", full_name="someone/PatternPy", stars=50, description="Chart shapes"
        ),
    ]
    discovery = Discovery(
        ProjectPaths(tmp_path, tmp_path / "root"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
    )
    discovery._store(found)  # pyright: ignore[reportPrivateUsage]
    return discovery


def shown(discovery: Discovery) -> set[str]:
    return set(names(discovery, categories=["chart-patterns"]))


def test_named_projects_appear_with_few_stars_and_sellers_and_bots_do_not(tmp_path: Path) -> None:
    assert shown(library(tmp_path)) == {
        "trendln",
        "smart-money-concepts",
        "candle-finder",
        "PatternPy",
    }


def test_a_removed_project_stays_away(tmp_path: Path) -> None:
    discovery = library(tmp_path)
    discovery.decide(1, "hidden", None)
    assert "trendln" not in shown(discovery)
    discovery._store([record(1, "trendln", full_name="GregoryMorse/trendln", stars=3)])  # pyright: ignore[reportPrivateUsage]
    assert "trendln" not in shown(discovery)


def test_a_named_project_is_one_exact_search_only_when_the_category_is_asked_for() -> None:
    texts = [query.text for query in plan([CATEGORY])]
    for name in CATEGORY.repositories:
        assert f"repo:{name} fork:true" in texts
    assert CATEGORY.on_demand and len(CATEGORY.repositories) == 9


def test_notes_show_only_on_the_right_projects(tmp_path: Path) -> None:
    discovery = library(tmp_path)
    cards = {c.full_name: c for c in (discovery.detail(i, "standard").card for i in range(1, 12))}
    assert {n.kind for n in cards["keithorange/PatternPy"].notes} == {"license", "later-candles"}
    assert [n.kind for n in cards["joshyattridge/smart-money-concepts"].notes] == ["later-candles"]
    assert not cards["GregoryMorse/trendln"].notes
    assert not cards["someone/PatternPy"].notes


def test_every_note_is_dated_linked_and_about_a_named_project() -> None:
    named = {name.casefold() for name in CATEGORY.repositories}
    for name in CATEGORY.repositories:
        for note in notes.for_repository(name):
            assert note.url.startswith(f"https://github.com/{name}/")
            assert note.kind != "later-candles" or "#L" in note.url
    assert set(notes._all()) <= named  # pyright: ignore[reportPrivateUsage]


def test_the_other_categories_give_the_same_results(tmp_path: Path) -> None:
    with_it, without = library(tmp_path / "a"), library(tmp_path / "b")
    without.definitions.set_enabled("chart-patterns", False)
    old, new = without.entries(), with_it.entries()
    for identity, entry in old.items():
        others = {k: v for k, v in new[identity].categories.items() if k != "chart-patterns"}
        assert others == entry.categories
        if entry.categories:
            assert new[identity].verdict.label == entry.verdict.label
    assert all(NAMED not in r for e in old.values() for r in e.categories.values())


def test_editing_the_built_in_keeps_its_names(tmp_path: Path) -> None:
    discovery = library(tmp_path)
    discovery.definitions.save(CATEGORY)
    saved, problem = discovery.definitions.load()
    mine = next(c for c in saved if c.id == "chart-patterns")
    assert not problem and mine.repositories == CATEGORY.repositories


@pytest.mark.parametrize("name", ["not a name", "owner", "a/b/c"])
def test_a_named_project_must_be_owner_and_name(name: str) -> None:
    with pytest.raises(ValueError):
        CATEGORY.model_validate({**CATEGORY.model_dump(), "repositories": [name]})
