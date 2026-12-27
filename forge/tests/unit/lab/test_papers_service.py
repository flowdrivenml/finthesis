"""Search, the library and refresh rules, on made-up papers. No network."""

import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from forge.lab.papers import cite, sources
from forge.lab.papers.models import Entry, Match, Paper, PaperLink
from forge.lab.papers.service import PAGE, Papers
from forge.shared.errors import FinThesisError

MICRO = "market-microstructure-developer"


def entry(number: int, *, strength: int = 2, **values: object) -> Entry:
    base: dict[str, object] = {
        "title": f"Order book paper number {number}",
        "authors": ["Ada Lovelace"],
        "sources": ["arxiv"],
        "arxiv_id": f"2601.{number:05d}",
        "links": [PaperLink(source="arxiv", url=f"https://arxiv.org/abs/2601.{number:05d}")],
        "published": date(2026, 1, 1) + timedelta(days=number % 300),
    }
    return Entry(
        paper=Paper.model_validate(base | values),
        matches=[Match(topic=MICRO, strength=strength, reason="title")],
        finance="listed under q-fin.TR",
    )


def service(tmp_path: Path, followed: list[str] | None = None) -> Papers:
    return Papers(lambda: followed or [], tmp_path / "data", tmp_path / "cache", lambda _: [])


def test_tabs_filters_and_sorting(tmp_path: Path) -> None:
    papers = service(tmp_path)
    nep = entry(2, strength=3, sources=["nep-rmg"], abstract="Liquidity and depth")
    code = entry(3, code_links=["https://github.com/a/b"])
    papers.store.replace([entry(1), nep, code])

    def titles(**options: object) -> list[str]:
        return [c.title[-1] for c in papers.search(**options).items]  # pyright: ignore[reportArgumentType]

    assert titles() == ["2", "3", "1"], "Strength first, then the date."
    assert titles(sort="newest") == ["3", "2", "1"]
    assert titles(sort="oldest") == ["1", "2", "3"]
    assert titles(tab="with_code") == ["3"]
    assert titles(source="repec") == ["2"]
    assert titles(q="LOVELACE depth") == ["2"]
    assert titles(topic="fpga-developer") == []
    assert service(tmp_path, ["fpga-developer"]).search().total == 0


def test_hidden_saved_and_notes_outlive_the_cache(tmp_path: Path) -> None:
    papers = service(tmp_path)
    papers.store.replace([entry(1), entry(2)])
    first, second = "arxiv:2601.00001", "arxiv:2601.00002"
    papers.change(first, hidden=True)
    papers.change(second, reading="reading")
    papers.change(second, note="Check the sample period.")
    assert [c.id for c in papers.search().items] == [second]
    assert [c.id for c in papers.search("hidden").items] == [first]

    papers.store.path.unlink()
    again = service(tmp_path)
    assert [c.id for c in again.search("reading").items] == [second]
    assert again.detail(second).note == "Check the sample period."
    # A fresh download does not bring a hidden paper back.
    again.store.replace([entry(1), entry(2)])
    assert [c.id for c in again.search().items] == [second]
    again.change(first, hidden=False)
    assert again.search().total == 2
    again.change(second, reading="none", note="")
    assert again.search("reading").total == 0 and again.library.items() == []


def test_a_paper_found_later_under_a_better_name_stays_hidden(tmp_path: Path) -> None:
    papers = service(tmp_path)
    url = "https://d.repec.org/n?u=RePEc:x:y:1"
    listed = entry(
        1, arxiv_id="", repec="RePEc:x:y:1", links=[PaperLink(source="nep-rmg", url=url)]
    )
    papers.store.replace([listed])
    papers.change("repec:RePEc:x:y:1", hidden=True)
    papers.store.replace([entry(1, repec="RePEc:x:y:1")])
    assert papers.search().total == 0 and papers.overview().hidden == 1


def test_missing_fields_are_said_not_invented(tmp_path: Path) -> None:
    papers = service(tmp_path)
    papers.store.replace([entry(1, authors=[], published=None, comments="12 pages, 3 figures")])
    found = papers.detail("arxiv:2601.00001")
    assert found.abstract == "" and found.citations is None and found.day is None
    assert found.length == "12 pages" and not found.dated
    with pytest.raises(FinThesisError):
        papers.detail("arxiv:0000.00000")


def test_citations_use_only_known_fields_and_escape_them() -> None:
    paper = entry(1, title="Risk & {return} at 100%", authors=["Ada Lovelace"]).paper
    text = cite.text(paper)
    assert text == (
        "Ada Lovelace (2026). Risk & {return} at 100%. arXiv:2601.00001. "
        "https://arxiv.org/abs/2601.00001"
    )
    bib = cite.bibtex(paper)
    assert r"title = {Risk \& \{return\} at 100\%}" in bib
    assert "journal" not in bib and "doi" not in bib
    nothing = entry(2, authors=[], published=None).paper
    assert "year" not in cite.bibtex(nothing) and "author" not in cite.bibtex(nothing)


def test_opening_the_page_never_makes_the_first_download(tmp_path: Path) -> None:
    calls: list[int] = []

    def feeds(_: Path) -> list[sources.Source]:
        return [sources.Source("arxiv", "arXiv", lambda _: calls.append(1) or [])]

    papers = Papers(lambda: [], tmp_path / "data", tmp_path / "cache", feeds)
    assert not papers.refresh(automatic=True).running and not calls
    assert not papers.overview().downloaded
    papers.refresh()
    papers.wait(10)
    assert len(calls) == 1 and papers.overview().downloaded
    papers.refresh(automatic=True)
    papers.wait(10)
    assert len(calls) == 1, "Not again within a day."
    papers.refresh()
    papers.wait(10)
    assert len(calls) == 2


def test_searching_twenty_thousand_papers_is_quick(tmp_path: Path) -> None:
    papers = service(tmp_path, [MICRO])
    words = "liquidity depth spread volatility " * 40
    papers.store.replace([entry(n, abstract=words) for n in range(20_000)])
    for number in range(0, 40):
        papers.library.change(entry(number), reading="to_read")
    assert papers.search().total == 20_000
    started = time.perf_counter()
    found = papers.search(q="volatility number 19999")
    elapsed = time.perf_counter() - started
    assert found.total >= 1 and len(found.items) <= PAGE
    print(f"search over 20,000 papers: {elapsed * 1000:.0f} ms")
    assert elapsed < 0.5
