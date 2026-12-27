"""Central banks, Crossref, Hugging Face and the reader's own feeds. No network."""

import json
from collections.abc import Mapping
from pathlib import Path

import httpx
import pytest

from forge.lab.papers import own, readers, sources, sync, topics
from forge.lab.papers.models import Entry, Paper, PaperLink
from forge.lab.papers.service import Papers, Sort, Tab
from forge.lab.papers.store import Store
from forge.shared.errors import FinThesisError

PUBLIC = "93.184.216.34"


def rss(items: str, title: str = "Feed") -> bytes:
    return f"<rss version='2.0'><channel><title>{title}</title>{items}</channel></rss>".encode()


def test_fed_splits_authors_from_the_abstract() -> None:
    body = rss(
        "<item><title>FEDS Paper: A shock</title>"
        "<link>https://www.federalreserve.gov/a.htm</link>"
        "<description><![CDATA[Ann One, Bo Two, and <a href='x'>Cy Three</a><br><br>"
        "We study things.]]></description>"
        "<pubDate>Thu, 17 Dec 2026 16:58:00 GMT</pubDate></item>"
    )
    (paper,) = readers.fed(body, "fed-feds")
    assert paper.title == "A shock" and paper.abstract == "We study things."
    assert paper.authors == ["Ann One", "Bo Two", "Cy Three"]
    assert paper.published and paper.published.isoformat() == "2026-12-17"


def works(*items: Mapping[str, object]) -> bytes:
    return json.dumps({"message": {"items": list(items)}}).encode()


def test_crossref_keeps_counts_and_no_abstract() -> None:
    item = {
        "DOI": "10.1111/JOFI.1",
        "title": ["<i>Liquidity</i> and prices"],
        "author": [{"given": "ADA", "family": "LOVELACE"}],
        "published": {"date-parts": [[2020, 3]]},
        "is-referenced-by-count": 812,
        "abstract": "<jats:p>Copyrighted.</jats:p>",
    }
    (paper,) = readers.crossref(works(item), "classics-x", journal="J", classic=True)
    assert paper.title == "Liquidity and prices" and paper.abstract == ""
    assert paper.authors == ["Ada Lovelace"] and paper.citations == 812 and paper.classic
    assert paper.doi == "10.1111/jofi.1" and paper.status == "published"
    created = item | {"created": {"date-parts": [[2026, 5, 9]]}}
    (ssrn,) = readers.crossref(works(created), "ssrn")
    assert ssrn.published and ssrn.published.isoformat() == "2026-05-09"
    assert readers.crossref(works(item | {"title": ["ANNOUNCEMENTS"]}), "ssrn") == []
    assert ssrn.status == "working_paper" and ssrn.citations is None and not ssrn.journal
    for broken in (b"not json", b"[]", b'{"message": {"items": [1]}}'):
        with pytest.raises(FinThesisError):
            readers.crossref(broken, "ssrn")


def test_hugging_face_is_an_arxiv_record_and_links_only_github_code() -> None:
    entry = {
        "paper": {
            "id": "2601.00001",
            "title": "Forecasting stock prices",
            "authors": [{"name": "Ada"}],
            "githubRepo": "javascript:alert(1)",
        }
    }
    (paper,) = readers.huggingface(json.dumps([entry]).encode())
    assert paper.arxiv_id == "2601.00001" and paper.code_links == []


def test_every_listed_source_has_a_switch(tmp_path: Path) -> None:
    listed = sources.builtin(tmp_path)
    assert {sources.group(s.id) for s in listed} == set(sources.GROUPS) - {"feeds"}
    assert not [s for s in listed if s.id == "bis" and s.store_abstracts]
    assert not [s for s in listed if s.id.startswith("journal-") and s.store_abstracts]
    assert all(s.every_days == 30 for s in listed if s.id.startswith("classics-"))


def test_general_journals_need_market_words() -> None:
    rules = topics.load()

    def paper(title: str, subject: str) -> Paper:
        return Paper(title=title, sources=["journal-x"], subjects=[subject], links=[])

    assert topics.finance(rules, paper("A theorem on matroids", "journal-finance"))
    assert not topics.finance(rules, paper("A theorem on matroids", "general"))
    assert topics.finance(rules, paper("Asset pricing with frictions", "general"))


@pytest.mark.parametrize(
    "url, address",
    [
        ("http://example.org/feed", PUBLIC),
        ("https://user:pw@example.org/feed", PUBLIC),
        ("https://example.org:8443/feed", PUBLIC),
        ("file:///etc/passwd", PUBLIC),
        ("https://localhost/feed", "127.0.0.1"),
        ("https://router.example/feed", "192.168.1.1"),
        ("https://meta.example/feed", "169.254.169.254"),
        ("https://six.example/feed", "::1"),
        ("https://mapped.example/feed", "::ffff:10.0.0.1"),
        ("https://shared.example/feed", "100.64.0.1"),
    ],
)
def test_own_feeds_refuse_unsafe_addresses(url: str, address: str) -> None:
    with pytest.raises(FinThesisError):
        own.public(url, lambda _: [address])
    with pytest.raises(FinThesisError):
        own.public("https://mixed.example/", lambda _: [PUBLIC, "10.0.0.1"])


def test_redirects_are_checked_again_and_the_checked_address_is_used() -> None:
    asked: list[tuple[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.host, request.headers["host"]))
        if request.headers["host"] == "good.example":
            return httpx.Response(302, headers={"location": "https://inside.example/x"})
        return httpx.Response(200, content=b"secret")

    addresses = {"good.example": [PUBLIC], "inside.example": ["10.1.1.1"]}
    client = httpx.Client(transport=httpx.MockTransport(answer))
    with pytest.raises(FinThesisError):
        own.download(client, "https://good.example/feed", addresses.__getitem__)
    assert asked == [(PUBLIC, "good.example")]


def test_reading_rss_atom_and_hostile_xml() -> None:
    title, papers = own.read(
        rss(
            "<item><title>One</title><link>https://e.org/1</link></item>"
            "<item><title>Bad</title><link>javascript:x</link></item>",
            "Blog",
        ),
        "feed-1",
    )
    assert title == "Blog" and [p.title for p in papers] == ["One"]
    atom = (
        b"<feed xmlns='http://www.w3.org/2005/Atom'><title>A</title><entry><title>T</title>"
        b"<link href='https://e.org/t'/><author><name>N</name></author></entry></feed>"
    )
    assert own.read(atom, "feed-1")[1][0].authors == ["N"]
    for bad in (b"<!DOCTYPE x [<!ENTITY a 'b'>]><rss/>", b"<html></html>", b"<rss"):
        with pytest.raises(FinThesisError):
            own.read(bad, "feed-1")


def entry(source: str, number: int, **values: object) -> Entry:
    url = f"https://e.org/{number}"
    base: dict[str, object] = {
        "title": f"Paper {number}",
        "sources": [source],
        "links": [PaperLink(source=source, url=url)],
    }
    return Entry(paper=Paper.model_validate(base | values), finance="x")


def test_switching_off_hides_but_never_removes_saved(tmp_path: Path) -> None:
    papers = Papers(list, tmp_path / "data", tmp_path / "cache", lambda _: [])
    papers.store.replace([entry("arxiv", 1), entry("nber", 2), entry("hf", 3)])

    def titles(tab: Tab = "for_you") -> list[str]:
        return [c.title for c in papers.search(tab).items]

    assert sorted(titles()) == ["Paper 1", "Paper 2"], "Hugging Face is off at first."
    papers.change("url:https://e.org/1", reading="to_read")
    papers.switch("arxiv", False)
    assert titles() == ["Paper 2"] and titles("reading") == ["Paper 1"]
    papers.switch("arxiv", True)
    assert len(titles()) == 2
    with pytest.raises(FinThesisError):
        papers.switch("nope", True)


def test_classics_and_sorting_by_citations(tmp_path: Path) -> None:
    papers = Papers(list, tmp_path / "data", tmp_path / "cache", lambda _: [])
    papers.store.replace(
        [
            entry("journal-a", 1, citations=5, classic=True, published="2001-01-01"),
            entry("journal-a", 2, citations=900, classic=True, published="1990-01-01"),
            entry("arxiv", 3, published="2026-01-01"),
            entry("arxiv", 4, published="2025-01-01"),
            entry("journal-a", 5, citations=0, published="2024-01-01"),
        ]
    )

    def titles(tab: Tab, sort: Sort) -> list[str]:
        return [c.title[-1] for c in papers.search(tab, sort=sort).items]

    assert titles("classics", "best") == ["2", "1"]
    assert titles("for_you", "cited") == ["5", "3", "4"], "Uncounted follow, never as zero."


def test_counts_are_asked_for_monthly(tmp_path: Path) -> None:
    calls: list[int] = []
    monthly = sources.Source("classics-x", "X", lambda _: calls.append(1) or [], every_days=30)
    store = Store(tmp_path)
    for day in (0, 1, 29, 31):
        sync.refresh(store, [monthly], httpx.Client(), now=1_000_000 + day * sync.DAY)
    assert len(calls) == 2


def test_a_feed_is_previewed_saved_and_removed(tmp_path: Path) -> None:
    body = rss("<item><title>One</title><link>https://e.org/1</link></item>", "Blog")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=body))
    papers = Papers(
        list,
        tmp_path / "data",
        tmp_path / "cache",
        client=lambda: httpx.Client(transport=transport),
        lookup=lambda _: [PUBLIC],
    )
    assert papers.preview_feed("https://e.org/feed").titles == ["One"]
    assert papers.library.feeds() == [], "A preview saves nothing."
    papers.add_feed("https://e.org/feed")
    ((identity, _, title),) = papers.library.feeds()
    assert title == "Blog"
    assert f"feed-{identity}" in [s.id for s in sources.builtin(papers.data)]
    papers.remove_feed(identity)
    assert papers.library.feeds() == []
