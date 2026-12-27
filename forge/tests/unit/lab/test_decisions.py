"""The reader's own removals and tags: they outlive the catalogue and beat the rules."""

from __future__ import annotations

from typing import Any

from forge.lab.discovery.models import Filters
from forge.lab.discovery.service import Discovery, SearchRequest

from .test_discovery import Fake, age, category, discovery, fake, item, sync

__all__ = ["discovery", "fake"]


def build(discovery: Discovery, fake: Fake) -> None:
    fake.results["topic:order-book"] = [
        item(1, "lobster", topics=["order-book"], stars=900, description="Books"),
        item(2, "bookworm", topics=["order-book"], stars=700),
    ]
    sync(discovery)


def shown(discovery: Discovery, **request: Any) -> list[str]:
    response = discovery.search(SearchRequest.model_validate(request))
    return [card.name for card in response.results]


def test_hidden_leaves_every_suggestion_view_and_count(discovery: Discovery, fake: Fake) -> None:
    build(discovery, fake)
    smart = discovery.create_collection("Smart", "smart", Filters(categories=["books"]))
    static = discovery.create_collection("Mine", "static", None)
    discovery.store.set_member(static, 1, True)
    discovery.store.set_bookmark(1, True)

    discovery.decide(1, "hidden", "not-trading")

    for filters in (
        Filters(),
        Filters(q="lobster"),
        Filters(categories=["books"]),
        Filters(sort="trending7"),
        Filters(status=["original"]),
    ):
        found = discovery.search(SearchRequest(filters=filters)).results
        assert "lobster" not in [card.name for card in found]
    assert shown(discovery, scope="collection", reference=smart) == ["bookworm"]
    overview = discovery.overview()
    assert (overview.repositories, overview.hidden, overview.saved) == (1, 1, 1)
    assert next(c.count for c in overview.categories if c.id == "books") == 1
    assert {c.id: c.count for c in overview.collections} == {smart: 1, static: 1}
    assert discovery.preview(category("probe", topics_any=["order-book"])).total == 1
    assert discovery.search(SearchRequest()).facets["categories"] == {"books": 1}


def test_hidden_stays_in_saved_and_hand_filled_collections(
    discovery: Discovery, fake: Fake
) -> None:
    build(discovery, fake)
    static = discovery.create_collection("Mine", "static", None)
    discovery.store.set_member(static, 1, True)
    discovery.store.set_bookmark(1, True)
    discovery.decide(1, "hidden", None)

    for request in (
        SearchRequest(scope="saved"),
        SearchRequest(scope="collection", reference=static),
    ):
        [card] = discovery.search(request).results
        assert (card.name, card.decision) == ("lobster", "hidden")


def test_hidden_survives_refresh_rename_restart_and_cache_clearing(
    discovery: Discovery, fake: Fake
) -> None:
    build(discovery, fake)
    discovery.decide(1, "hidden", "not-useful")
    [first] = discovery.hidden()

    fake.results["topic:order-book"][0] = item(
        1, "renamed", owner="elsewhere", topics=["order-book"], stars=5000
    )
    age(discovery)
    sync(discovery)
    assert shown(discovery) == ["bookworm"]
    assert discovery.hidden()[0].name == "elsewhere/renamed"

    again = Discovery(
        discovery.paths,
        data=discovery.store.data,
        cache=discovery.store.cache_folder,
        github=discovery.github,
        packages=discovery.packages,
    )
    assert shown(again) == ["bookworm"]

    again.store.clear_cache()
    [listed] = again.hidden()
    assert (listed.name, listed.reason, listed.cached) == ("acme/lobster", "not-useful", False)
    assert listed.decided_at == first.decided_at
    assert again.overview().hidden == 1
    sync(again)
    assert shown(again) == ["bookworm"]


def test_undo_and_restore_return_a_repository(discovery: Discovery, fake: Fake) -> None:
    build(discovery, fake)
    discovery.decide(1, "hidden", None)
    discovery.decide(1, None, None)
    assert shown(discovery) == ["lobster", "bookworm"]
    assert discovery.hidden() == []

    discovery.decide(1, "hidden", None)
    discovery.store.clear_cache()
    discovery.decide(1, None, None)  # Restore needs no cached copy.
    assert discovery.hidden() == []


def test_a_reason_added_later_keeps_the_date(discovery: Discovery, fake: Fake) -> None:
    build(discovery, fake)
    discovery.decide(1, "hidden", None)
    with discovery.store.library() as db:
        db.execute("UPDATE decision SET decided_at='2020-01-01T00:00:00+00:00'")
    discovery.decide(1, "hidden", "not-trading")
    [listed] = discovery.hidden()
    assert (listed.reason, listed.decided_at) == ("not-trading", "2020-01-01T00:00:00+00:00")


def test_a_trading_tag_is_stored_and_kept(discovery: Discovery, fake: Fake) -> None:
    build(discovery, fake)
    discovery.decide(2, "trading", None)
    discovery.store.clear_cache()
    [card] = discovery.search(SearchRequest()).results
    assert (card.name, card.decision) == ("bookworm", "trading")
    assert discovery.hidden() == []
