"""Papers: parsing, safety, matching and merging on made-up samples. No network."""

import threading
import tomllib
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

import httpx
import pytest

from forge.lab.papers import feeds, fetch, merge, sources, sync, topics
from forge.lab.papers.models import Paper, PaperLink
from forge.lab.papers.store import Store
from forge.shared.errors import FinThesisError


def atom(*entries: str) -> bytes:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">'
        + "".join(entries)
        + "</feed>"
    ).encode()


def entry(
    number: str = "2601.00001v1",
    title: str = "Order flow in a limit order book",
    abstract: str = "We study markets.",
    category: str = "q-fin.TR",
    extra: str = "",
) -> str:
    return (
        f"<entry><id>http://arxiv.org/abs/{number}</id><title>{escape(title)}</title>"
        f"<summary>{escape(abstract)}</summary><published>2026-01-02T00:00:00Z</published>"
        f'<author><name>Ada Lovelace</name></author><category term="{category}"/>{extra}</entry>'
    )


def rdf(link: str, title: str, creator: str = "Lovelace, Ada") -> bytes:
    return (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:rss="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<rss:item><rss:title>{title}</rss:title><rss:link>{escape(link)}</rss:link>"
        f"<rss:description>About risk.</rss:description><dc:creator>{creator}</dc:creator>"
        "<dc:date>2026-01-01</dc:date></rss:item></rdf:RDF>"
    ).encode()


def rss(title: str, abstract: str, number: str = "w100") -> bytes:
    return (
        "<rss><channel><item>"
        f"<title>{title} -- by Ada Lovelace, Alan Turing</title>"
        f"<description>{abstract}</description>"
        f"<link>https://www.nber.org/papers/{number}#fromrss</link></item></channel></rss>"
    ).encode()


def paper(**values: object) -> Paper:
    base: dict[str, object] = {
        "title": "A study of order book resilience",
        "authors": ["Ada Lovelace"],
        "sources": ["arxiv"],
        "links": [PaperLink(source="arxiv", url="https://arxiv.org/abs/1")],
    }
    return Paper.model_validate(base | values)


def test_arxiv_fields_and_versions() -> None:
    (found,) = feeds.arxiv(atom(entry("2601.00001v3")))
    assert (found.arxiv_id, found.arxiv_version, found.status) == ("2601.00001", 3, "preprint")
    assert found.links[0].url == "https://arxiv.org/abs/2601.00001"
    assert found.citations is None
    older = feeds.arxiv(atom(entry("2601.00001v1", title="Old title of the same work")))[0]
    index = merge.Index([older])
    index.add(found)
    kept = index.papers
    assert len(kept) == 1 and kept[0].arxiv_version == 3 and kept[0].title == found.title


def test_missing_fields_and_error_entries() -> None:
    bare = "<entry><id>http://arxiv.org/abs/2601.00002</id><title>Only a title</title></entry>"
    error = "<entry><id>http://arxiv.org/api/errors#x</id><title>Error</title></entry>"
    (found,) = feeds.arxiv(atom(bare, error))
    assert found.authors == [] and found.abstract == "" and found.published is None


def test_nep_links_to_the_same_arxiv_paper() -> None:
    link = "https://d.repec.org/n?u=RePEc:arx:papers:2601.00001&r=&r=rmg"
    (listed,) = feeds.nep(rdf(link, "Order flow in a limit order book"), "nep-rmg")
    assert listed.arxiv_id == "2601.00001" and listed.status == "preprint"
    index = merge.Index(feeds.arxiv(atom(entry())))
    index.add(listed)
    kept = index.papers
    assert len(kept) == 1 and kept[0].sources == ["arxiv", "nep-rmg"]
    assert len(kept[0].links) == 2


@pytest.mark.parametrize(
    "body",
    [
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>',
        b'<!DOCTYPE x SYSTEM "file:///etc/passwd"><x/>',
        '<!DOCTYPE x [<!ENTITY a "a">]><x>&a;</x>'.encode("utf-16"),
        b"<feed><entry>",
        b"not xml",
        b"<x>&undefined;</x>",
    ],
)
def test_hostile_or_broken_xml_is_refused(body: bytes) -> None:
    with pytest.raises(FinThesisError):
        feeds.parse(body)


def test_downloaded_text_is_plain() -> None:
    title = "&lt;script&gt;alert(1)&lt;/script&gt; Returns &#13; of stocks"
    (found,) = feeds.nep(rdf("https://example.org/p", title), "nep-fmk")
    assert found.title == "alert(1) Returns of stocks"
    assert feeds.clean("<b>Bold</b> a\x07b") == "Bold ab"


@pytest.mark.parametrize(
    "link",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "data:text/html,x",
        "https://a@b.org/x",
        "//x.org",
    ],
)
def test_unsafe_links_are_dropped(link: str) -> None:
    assert feeds.safe_url(link) == ""
    assert feeds.nep(rdf(link, "A paper about markets"), "nep-fmk") == []


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_requests_identify_the_app_and_nothing_else() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"<x/>")

    fetch.get(client(handler), "https://nep.repec.org/a", ["nep.repec.org"])
    assert seen[0].headers["user-agent"] == fetch.AGENT and "@" not in fetch.AGENT


@pytest.mark.parametrize(
    "location", ["http://nep.repec.org/a", "https://127.0.0.1/a", "https://evil.example/a"]
)
def test_redirects_are_rechecked(location: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "nep.repec.org" and request.url.scheme == "https"
        return httpx.Response(302, headers={"location": location})

    with pytest.raises(FinThesisError, match="does not contact"):
        fetch.get(client(handler), "https://nep.repec.org/a", ["nep.repec.org"])


def test_retries_wait_and_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    calls: list[int] = []

    def busy(_: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "7"})

    with pytest.raises(FinThesisError, match="429"):
        fetch.get(client(busy), "https://a.org/", ["a.org"], sleep=waits.append)
    assert len(calls) == 3 and waits == [7.0, 7.0]

    def later(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"retry-after": "3600"})

    with pytest.raises(FinThesisError, match="later"):
        fetch.get(client(later), "https://a.org/", ["a.org"], sleep=waits.append)

    def offline(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    with pytest.raises(FinThesisError, match="could not be reached"):
        fetch.get(client(offline), "https://a.org/", ["a.org"])
    monkeypatch.setattr(fetch, "MAX_BYTES", 10)
    huge = client(lambda _: httpx.Response(200, content=b"x" * 11))
    with pytest.raises(FinThesisError, match="more than"):
        fetch.get(huge, "https://a.org/", ["a.org"])


def test_one_request_every_three_seconds_across_processes(tmp_path: Path) -> None:
    waits: list[float] = []
    with fetch.paced(tmp_path, 3.0, waits.append):
        pass
    # Another process opens the same file and must wait out the rest.
    with fetch.paced(tmp_path, 3.0, waits.append):
        pass
    assert waits[0] == 0 and 2.5 < waits[1] <= 3.0


def test_the_rules_name_real_topics() -> None:
    rules = topics.load()
    assert rules.name("market-microstructure-developer") == "Market Microstructure Developer"
    assert rules.name("rates-and-macro") == "Rates and macro"


def test_codes_come_before_words_and_reasons_are_kept() -> None:
    rules = topics.load()
    listed = paper(title="On something", subjects=["q-fin.TR"])
    assert topics.finance(rules, listed) == "listed under q-fin.TR"
    (first,) = topics.match(rules, listed)
    assert (first.topic, first.strength) == ("market-microstructure-developer", 3)
    worded = paper(title="Optimal execution under price impact")
    reasons = {m.topic: m.reason for m in topics.match(rules, worded)}
    assert reasons["execution-algorithm-developer"] == "title: “optimal execution”"


@pytest.mark.parametrize(
    ("title", "abstract"),
    [
        ("The trade-off between depth and width", "We train transformers on a benchmark."),
        ("Stochastic gradient methods", "Each market of the mixture has a portfolio of models."),
        ("Pricing carbon", "One mention of a stock market is not enough."),
    ],
)
def test_machine_learning_needs_clear_market_evidence(title: str, abstract: str) -> None:
    assert not topics.finance(topics.load(), paper(title=title, abstract=abstract))


def test_hyphens_do_not_hide_a_term() -> None:
    found = paper(title="Forecasting financial time-series", abstract="")
    assert topics.finance(topics.load(), found) == "title says “financial time-series”"


def test_merging_is_careful() -> None:
    nber = paper(
        sources=["nber"], nber="w1", links=[PaperLink(source="nber", url="https://n.org/1")]
    )
    assert merge.same(paper(arxiv_id="1"), nber)
    assert not merge.same(paper(), paper(authors=["Alan Turing"]))
    assert not merge.same(paper(), paper(authors=["Ada Lovelace", "Alan Turing"]))
    assert not merge.same(paper(authors=[]), paper(authors=[]))
    assert not merge.same(paper(title="Market making"), paper(title="Market making"))
    assert not merge.same(paper(arxiv_id="1"), paper(arxiv_id="2"))
    assert not merge.same(paper(doi="10.1/a"), paper(doi="10.1/b"))
    assert merge.same(paper(doi="10.1/a", title="One"), paper(doi="10.1/a", title="Two"))


def source(
    identity: str, read: Callable[[httpx.Client], list[Paper]], abstracts: bool = True
) -> sources.Source:
    return sources.Source(identity, identity, read, abstracts)


def test_one_failing_source_loses_nothing(tmp_path: Path) -> None:
    store = Store(tmp_path)
    good = source("arxiv", lambda _: feeds.arxiv(atom(entry())))
    sync.refresh(store, [good], httpx.Client(), now=100)

    def broken(_: httpx.Client) -> list[Paper]:
        raise FinThesisError("The source could not be reached.")

    other = source("nber", lambda _: feeds.nber(rss("Monetary policy and banks", "Rates.")))
    report = sync.refresh(store, [source("arxiv", broken), other], httpx.Client(), now=200)
    assert report.errors == {"arxiv": "The source could not be reached."}
    assert len(store.entries()) == 2
    succeeded, tried, error, received = store.states()["arxiv"]
    assert (succeeded, tried, received) == (100, 200, 1) and error


def test_abstracts_are_matched_but_not_kept_when_terms_are_unread(tmp_path: Path) -> None:
    abstract = "We study the stock market. Option pricing errors make option pricing hard."
    store = Store(tmp_path)

    def read(_: httpx.Client) -> list[Paper]:
        return feeds.nber(rss("A new paper", abstract))

    sync.refresh(store, [source("nber", read, abstracts=False)], httpx.Client())
    (kept,) = store.entries()
    assert kept.paper.abstract == "" and kept.matches and "stock market" in kept.finance
    assert abstract.encode() not in (tmp_path / "papers.db").read_bytes()
    assert sources.builtin(tmp_path)[-1].store_abstracts is False


def test_cache_clearing_cancel_and_when_to_refresh(tmp_path: Path) -> None:
    store = Store(tmp_path)
    assert not sync.due(store, 10**9), "Nothing downloads before the first request."
    stop = threading.Event()
    stop.set()
    good = source("arxiv", lambda _: feeds.arxiv(atom(entry())))
    assert sync.refresh(store, [good], httpx.Client(), stop).cancelled
    sync.refresh(store, [good], httpx.Client(), now=1000)
    assert not sync.due(store, 1000 + sync.DAY - 1) and sync.due(store, 1000 + sync.DAY)
    store.path.unlink()
    assert store.entries() == []


def test_followed_specializations_decide_for_you(tmp_path: Path) -> None:
    store = Store(tmp_path)
    good = source("arxiv", lambda _: feeds.arxiv(atom(entry())))
    sync.refresh(store, [good], httpx.Client())
    (only,) = store.entries()
    assert sync.relevant(only, [])
    assert sync.relevant(only, ["market-microstructure-developer"])
    assert not sync.relevant(only, ["fpga-developer"])


EXAMPLES = tomllib.loads(Path(__file__).with_name("papers_examples.toml").read_text())["paper"]


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["title"][:40] for e in EXAMPLES])
def test_reviewed_examples_keep_their_verdict(example: dict[str, object]) -> None:
    values = {key: value for key, value in example.items() if key != "finance"}
    assert bool(topics.finance(topics.load(), paper(**values))) is example["finance"]


def test_prediction_markets_are_a_topic_and_sports_prediction_is_not() -> None:
    rules = topics.load()
    found = paper(title="Pricing event contracts on Polymarket", sources=["arxiv"])
    assert topics.finance(rules, found)
    assert "prediction-market-developer" in [m.topic for m in topics.match(rules, found)]
    assert rules.name("prediction-market-developer") == "Prediction markets"
    sports = paper(
        title="Predicting football match results",
        abstract="We predict sports outcomes. Football prediction with neural networks.",
    )
    assert "prediction-market-developer" not in [m.topic for m in topics.match(rules, sports)]
