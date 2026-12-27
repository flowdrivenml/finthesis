"""Recent small projects and curated lists, kept apart from ordinary results."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from forge.lab.discovery import Discovery
from forge.lab.discovery.models import Filters, Repository
from forge.lab.discovery.service import SearchRequest
from forge.lab.discovery.sync import emerging_queries, emerging_since
from forge.shared.paths import ProjectPaths


def record(identity: int, name: str, **values: Any) -> Repository:
    base: dict[str, Any] = {
        "id": identity,
        "full_name": "acme/" + name,
        "name": name,
        "owner": "acme",
        "owner_id": identity,
        "url": "https://github.com/acme/" + name,
        "topics": ["order-book"],
        "stars": 900,
        "created_at": "2019-01-01T00:00:00Z",
        "pushed_at": "2026-01-01T00:00:00Z",
    }
    return Repository.model_validate(base | values)


def catalogue(tmp_path: Path) -> Discovery:
    discovery = Discovery(
        ProjectPaths(tmp_path, tmp_path / "root"),
        data=tmp_path / "library",
        cache=tmp_path / "cache",
    )
    today = datetime.now(UTC).isoformat()
    discovery._store(  # pyright: ignore[reportPrivateUsage]
        [
            record(1, "established"),
            record(2, "newcomer", stars=4, created_at=today),
            record(3, "too-new-to-say", stars=1, created_at=today),
            record(4, "awesome-order-books", topics=["order-book", "awesome-list"]),
        ]
    )
    return discovery


def names(discovery: Discovery, **filters: Any) -> list[str]:
    request = SearchRequest(filters=Filters(**filters))
    return sorted(card.name for card in discovery.search(request).results)


def test_small_recent_projects_appear_only_in_emerging(tmp_path: Path) -> None:
    discovery = catalogue(tmp_path)
    specialization = ["market-microstructure-developer"]
    assert names(discovery, specializations=specialization) == ["established"]
    assert names(discovery, specializations=specialization, emerging=True) == ["newcomer"]
    assert names(discovery, categories=["market-microstructure"]) == ["established"]


def test_curated_lists_appear_only_in_learn(tmp_path: Path) -> None:
    discovery = catalogue(tmp_path)
    assert "awesome-order-books" not in names(discovery)
    assert names(discovery, learn=True) == ["awesome-order-books"]


def test_a_repository_only_a_view_knows_is_not_pruned_first(tmp_path: Path) -> None:
    discovery = catalogue(tmp_path)
    with discovery.store.cache() as db:
        held = {r[0] for r in db.execute("SELECT repository_id FROM emerging_match")}
        listed = {r[0] for r in db.execute("SELECT repository_id FROM learn_match")}
    assert held == {2} and listed == {4}


def test_the_search_text_is_stable_within_a_quarter() -> None:
    assert emerging_since(date(2026, 1, 1)) == date(2025, 10, 1)
    assert emerging_since(date(2026, 4, 1)) == emerging_since(date(2026, 6, 30)) == date(2026, 1, 1)
    assert emerging_since(date(2026, 12, 27)) == date(2026, 7, 1)
    assert [q.text for q in emerging_queries(["a", "a", "b"], date(2026, 7, 1))] == [
        "topic:a created:>=2026-07-01 stars:>=3",
        "topic:b created:>=2026-07-01 stars:>=3",
    ]


def test_only_followed_work_adds_searches(tmp_path: Path) -> None:
    discovery = catalogue(tmp_path)
    recent = discovery.synchronizer._recent  # pyright: ignore[reportPrivateUsage]
    assert recent(set()) == []
    discovery.store.set_following("market-microstructure-developer", True)
    found = [q.text for q in recent(set())]
    assert found and all(" created:>=" in text for text in found)
    assert recent({"backtesting"}) == []
