"""Sharing research: what a post says, what stops it, and that nothing is sent."""

import json
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import community, community_check, my_rows
from forge.studio.app import create_app
from forge.studio.session import Session
from forge.tests.integration.test_studio_my_data import context  # noqa: F401  # pyright: ignore[reportUnusedImport]
from forge.tests.integration.test_studio_my_rows import put

BTC = {
    "id": "bybit:linear:BTCUSDT",
    "symbol": "BTCUSDT",
    "instrument": "perpetual",
    "base": "BTC",
    "quote": "USDT",
    "settle": "USDT",
}


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def project(context: ApplicationContext) -> projects.Project:  # noqa: F811
    projects.initialize(context.paths, "test-funding-study")
    return projects.resolve(context.paths, "test-funding-study")


def request(**changes: object) -> community.CommunityRequest:
    return community.CommunityRequest.model_validate(
        {
            "kind": "research",
            "topic": "Funding and liquidations",
            "title": "Test question?",
            "answers": {"did": "Test method.", "result": "Test outcome."},
        }
        | changes
    )


def compose(**changes: object) -> community.CommunityPost:
    return community.compose(request(**changes), community._Used(lines=[], sources=[], names=[]))  # pyright: ignore[reportPrivateUsage]


KEY = "ghp_" + "a1B2" * 8


@pytest.mark.parametrize("field", ["title", "did", "result", "code"])
@pytest.mark.parametrize(
    ("text", "what"),
    [
        (KEY, "a key or password"),
        ("api_key = hunter2hunter2", "a key or password"),
        ("aB3" * 20, "a key or password"),
        ("-----BEGIN PRIVATE KEY-----", "a key or password"),
        ("see /home/test-person/research", "a private folder"),
        (r"C:\Users\test\secret", "a private folder"),
        ("~/research/notes", "a private folder"),
        ("write to someone@example.com", "an email address"),
        ("in trades-2024.parquet", "a file name"),
        ("1700000000,42000.5,42100.0,41900.2,42050.1", "what looks like rows of data"),
        ("deadbeef" * 5, "something that may be a key"),
    ],
)
def test_each_field_is_checked(field: str, text: str, what: str) -> None:
    changes: dict[str, object] = {"title": text} if field == "title" else {}
    if field == "code":
        changes = {"code": text}
    elif field != "title":
        changes = {"answers": {"did": "Test.", "result": "Test."} | {field: text}}
    post = compose(**changes)
    assert what in [finding.what for finding in post.findings]
    assert not post.url and not post.text
    accepted = compose(**changes, accepted=True)
    # A key, and a link that is not to GitHub, cannot be passed over.
    stopped = any(finding.blocking for finding in post.findings)
    assert bool(accepted.url) != stopped
    if what == "a key or password":
        assert stopped
        assert all(text not in finding.excerpt for finding in post.findings if len(text) > 12)


def test_ordinary_text_passes() -> None:
    text = (
        "I sorted all days by funding, 2021 to 2024, and/or compared returns: 0.4 % on 1,000 days.\n"
        "Ставка финансирования. 资金费率. https://example.org/a/b"
    )
    assert community_check.check({"Question": text}) == []


def test_the_post_and_the_address() -> None:
    post = compose(
        title="  Does funding\npredict? ",
        answers={"did": "Sorted days.\n\nThen compared.", "result": "Nothing & nothing = 0#"},
        code="https://github.com/test-owner/test-repo.git",
    )
    assert post.title == "Does funding predict?"
    assert [s.heading for s in post.sections] == ["What I did", "What came out", "Code"]
    for part in (post.title, "Funding and liquidations", "Sorted days.", "test-owner/test-repo"):
        assert part in post.text
    address = urlsplit(post.url)
    assert address.scheme == "https" and address.netloc == "github.com"
    assert address.path == "/flowdrivenml/finthesis/discussions/new"
    query = parse_qs(address.query)
    assert query["category"] == ["research"]
    assert query["topic"] == ["Funding and liquidations"]
    assert query["result"] == ["Nothing & nothing = 0#"]
    assert not post.long


def test_a_long_text_is_copied_not_put_in_the_address() -> None:
    post = compose(answers={"did": "слово " * 2000, "result": "Test."})
    assert post.long and len(post.url) < 1000
    assert "слово " * 100 in post.text
    with pytest.raises(Exception, match="20,000"):
        compose(answers={"did": "a " * 20_000, "result": "Test."})


def test_every_field_and_a_known_topic_are_needed() -> None:
    for changes in ({"title": " "}, {"answers": {"did": "x"}}, {"topic": "Memes"}):
        with pytest.raises(Exception, match=r"Fill in|topic"):
            compose(**changes)


def test_data_is_described_without_file_names_or_folders(
    context: ApplicationContext,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = project(context)
    store = Store(context.paths)
    put(
        store,
        "bybit/linear/funding-btc",
        "2024-01-05",
        "2024-03-01",
        type="funding",
        source="bybit",
        market=BTC,
    )
    put(store, "bybit/linear/bars-btc", "2024-02-01", type="bars-1d", source="bybit", market=BTC)
    put(
        store,
        "my-files/client-acme-export",
        "2025-01-01",
        type="secret-column",
        source="my-files",
        market=BTC,
    )
    put(store, "deribit/option/x", "2025-01-01", type="trades", source="deribit", market=BTC)
    for name in (
        "bybit/linear/funding-btc",
        "bybit/linear/bars-btc",
        "my-files/client-acme-export",
        "deribit/option/x",
    ):
        use.record(store, made, name)
    reader = my_rows.Reader(lambda: Store(context.paths))
    shared = community.share(context, reader, made)
    texts = [line.text for line in shared.data]
    assert texts == [
        "My own data, data, January 2025.",
        "Bybit, BTC/USDT perpetual, 1 day bars and funding, January 2024 to March 2024.",
        "Deribit, BTC/USDT perpetual, trades, January 2025.",
    ]
    assert "acme" not in shared.model_dump_json().lower()
    assert str(context.paths.root) not in shared.model_dump_json()
    assert shared.suggested == "Funding and liquidations"
    assert "Deribit" in shared.restricted and "Bybit" not in shared.restricted
    used = community._used(context, reader, made)  # pyright: ignore[reportPrivateUsage]
    post = community.compose(request(removed=["deribit|BTC/USDT perpetual"]), used)
    data = next(s.text for s in post.sections if s.heading == "Data")
    assert "Deribit" not in data and data.endswith("Get it from Bybit with FinThesis.")
    named = community.compose(
        request(answers={"did": "I read client-acme-export", "result": "x"}), used
    )
    assert "the name of a dataset on your computer" in [f.what for f in named.findings]


def test_suggestions() -> None:
    assert community.suggest("Order book imbalance") == "Order books"
    assert community.suggest("Moving average test") == "Strategy testing"
    assert community.suggest("Notes", "Alpaca, AAPL, bars.") == "Stocks"
    assert community.suggest("Notes") == ""


@pytest.mark.asyncio
async def test_drafts_stay_until_deleted_and_nothing_leaves(
    context: ApplicationContext,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = project(context)

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("Sharing must not use the network.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    session = Session(0)
    app = create_app(context, session, browser=False)
    headers = {"origin": session.origin, "x-finthesis": "studio"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin,
        cookies={session.cookie: session.secret()},
        headers=headers,
    ) as client:
        where = f"/api/v1/community/projects/{made.id}"
        assert (await client.get(where)).json()["draft"] is None
        draft = {"kind": "question", "title": "Half a question", "answers": {"tried": "a"}}
        assert (await client.post(where + "/save", json=draft)).status_code == 204
        assert (await client.get(where)).json()["draft"]["title"] == "Half a question"
        body = draft | {"topic": "Risk"}
        post = (await client.post(where + "/post", json=body)).json()
        assert post["url"].startswith("https://github.com/flowdrivenml/finthesis/discussions/new?")
        assert (await client.post(where + "/forget", json={})).status_code == 204
        assert (await client.get(where)).json()["draft"] is None


def listed(number: int = 1, **changes: object) -> dict[str, object]:
    return {
        "kind": "research",
        "topic": "Risk",
        "title": f"Test post {number}",
        "url": f"https://github.com/flowdrivenml/finthesis/discussions/{number}",
        "author": "test-author",
        "date": "2026-01-01T00:00:00Z",
        "replies": 0,
        "active": "2026-01-01T00:00:00Z",
    } | changes


def document(*posts: object) -> bytes:
    return json.dumps({"version": 1, "posts": posts}).encode()


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"<html>",
        b"[]",
        b"{}",
        b'{"version":2,"posts":[]}',
        b'{"version":1,"posts":{}}',
        b"[" * 100_000,
    ],
)
def test_a_broken_list_is_refused(content: bytes) -> None:
    with pytest.raises(FinThesisError, match="could not be read"):
        community.read_list(content, community.words())


def test_only_good_entries_are_kept_newest_first() -> None:
    bad = [
        listed(url="https://github.com/someone/else/discussions/1"),
        listed(url="https://github.com/flowdrivenml/finthesis/discussions/1/../../evil"),
        listed(url="javascript:alert(1)"),
        listed(url="https://github.com.example.org/flowdrivenml/finthesis/discussions/1"),
        listed(kind="advert"),
        listed(topic="Memes"),
        listed(title="\u202e"),
        listed(replies=-1),
        listed(replies="3"),
        listed(date="yesterday"),
        listed(date="2026-01-01T00:00:00"),
        "text",
        None,
    ]
    good = [
        listed(1),
        listed(2, active="2026-02-01T00:00:00Z", title="<script>x</script>\x00" + "a" * 500),
    ]
    found = community.read_list(document(*bad, *good), community.words())
    assert [entry.url[-1] for entry in found] == ["2", "1"]
    assert found[0].title.startswith("<script>x</script>a") and len(found[0].title) == 200


def test_ten_thousand_posts() -> None:
    posts = [listed(n) for n in range(1, 10_101)]
    assert len(community.read_list(document(*posts), community.words())) == 10_000


def test_the_request_says_nothing_about_the_person(
    context: ApplicationContext,  # noqa: F811
) -> None:
    project(context)
    seen: list[httpx.Request] = []
    reply = [httpx.Response(200, content=document(listed()))]

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if not reply:
            raise httpx.ConnectError("offline")
        return reply.pop()

    transport = httpx.MockTransport(answer)
    assert community.saved(context) is None
    found = community.look(context, transport)
    assert community.saved(context) == found and len(found.posts) == 1
    assert str(seen[0].url) == (
        "https://raw.githubusercontent.com/flowdrivenml/finthesis/community-list/posts.json"
    )
    assert seen[0].method == "GET" and not seen[0].content
    sent = str(seen[0].url) + str(seen[0].headers)
    assert "funding" not in sent.lower() and "test-" not in sent

    # Offline, missing, moved away or huge: the saved list stays as it was.
    for response, message in (
        (None, "cannot be reached"),
        (httpx.Response(404), "no list"),
        (httpx.Response(302, headers={"location": "https://example.org"}), "did not give"),
        (httpx.Response(200, content=b"x" * (9 * 1024**2)), "too large"),
        (httpx.Response(200, content=b"broken"), "could not be read"),
    ):
        reply[:] = [response] if response else []
        with pytest.raises(FinThesisError, match=message):
            community.look(context, transport)
        assert community.saved(context) == found
    assert all(request.url.host == "raw.githubusercontent.com" for request in seen)


def test_the_switch_stops_every_request(context: ApplicationContext) -> None:  # noqa: F811
    def never(_: httpx.Request) -> httpx.Response:
        raise AssertionError("Turned off.")

    community.switch(context, False)
    with pytest.raises(FinThesisError, match="turned off"):
        community.look(context, httpx.MockTransport(never))
