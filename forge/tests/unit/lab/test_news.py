"""News from saved real responses. Nothing here touches the network."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from forge.lab.news import sources
from forge.lab.news.service import News
from forge.shared.errors import FinThesisError

FIXTURES = Path(__file__).parents[2] / "fixtures" / "news"
BYBIT = (FIXTURES / "bybit.json").read_bytes()
MONETARY = (FIXTURES / "press_monetary.xml").read_bytes()
SPEECHES = (FIXTURES / "speeches.xml").read_bytes()
EMPTY = b'<rss version="2.0"><channel><title>t</title></channel></rss>'
# Well after everything in the fixtures.
NOW = 1_800_000_000.0

type Answer = Callable[[httpx.Request], httpx.Response]


def usual(request: httpx.Request) -> httpx.Response:
    if request.url.host == "api.bybit.com":
        return httpx.Response(200, content=BYBIT)
    name = request.url.path.rsplit("/", 1)[-1]
    body = {"press_monetary.xml": MONETARY, "speeches.xml": SPEECHES}.get(name, EMPTY)
    return httpx.Response(200, content=body, headers={"ETag": f'"{name}"'})


class Studio:
    """A News service with a clock and a pretend network."""

    def __init__(self, folder: Path) -> None:
        self.now = NOW
        self.answer: Answer = usual
        self.seen: list[httpx.Request] = []
        self.news = News(folder, client=self.client, clock=lambda: self.now)

    def client(self) -> httpx.Client:
        def handle(request: httpx.Request) -> httpx.Response:
            self.seen.append(request)
            return self.answer(request)

        return httpx.Client(transport=httpx.MockTransport(handle))

    def status(self, source: str):
        return next(s for s in self.news.overview().sources if s.id == source)


@pytest.fixture
def studio(tmp_path: Path) -> Studio:
    return Studio(tmp_path / "news")


def bybit_with(**changes: object) -> bytes:
    data = json.loads(BYBIT)
    data["result"]["list"] = [data["result"]["list"][0] | changes]
    return json.dumps(data).encode()


def test_nothing_is_contacted_until_collection_is_turned_on(studio: Studio) -> None:
    studio.news.start()
    assert not studio.news.collecting()
    assert studio.news.overview().sources[0].checked_at is None
    assert studio.seen == []
    assert not studio.news.store.path.exists()


def test_real_responses_become_items_once(studio: Studio) -> None:
    studio.news.refresh()
    studio.news.refresh()
    page = studio.news.page()
    assert page.total == len({item.url for item in page.items}) == 14
    assert [i.published_at for i in page.items] == sorted(
        (i.published_at for i in page.items), reverse=True
    )
    kinds = {item.type for item in page.items}
    assert {"Listing", "Delisting", "Maintenance", "Speech", "Rate decision", "Other"} <= kinds
    assert all(item.url.startswith("https://") for item in page.items)
    assert all(item.first_seen_at == "2027-01-15T08:00:00Z" for item in page.items)
    listed = [m for item in page.items if item.type == "Listing" for m in item.markets]
    assert listed and all(m.endswith(("USDT", "USDC")) for m in listed)


def test_publish_time_is_used_not_the_authors_date() -> None:
    row = json.loads(BYBIT)["result"]["list"][0]
    found = sources.bybit(bybit_with(dateTimestamp=1))[0]
    assert found.published_at == sources.bybit(bybit_with())[0].published_at
    assert row["publishTime"] != row["dateTimestamp"]


def test_first_seen_never_changes_and_a_new_title_is_recorded(studio: Studio) -> None:
    studio.answer = lambda r: (
        httpx.Response(200, content=bybit_with(title="First wording"))
        if r.url.host == "api.bybit.com"
        else httpx.Response(200, content=EMPTY)
    )
    studio.news.refresh()
    first = studio.news.page().items[0]
    studio.now += 120
    studio.answer = lambda r: (
        httpx.Response(200, content=bybit_with(title="Second wording"))
        if r.url.host == "api.bybit.com"
        else httpx.Response(200, content=EMPTY)
    )
    studio.news.refresh()
    [item] = studio.news.page().items
    assert (item.title, item.new_title) == ("First wording", "Second wording")
    assert item.first_seen_at == first.first_seen_at
    assert item.changed_at > item.first_seen_at
    with pytest.raises(sqlite3.IntegrityError), sqlite3.connect(studio.news.store.path) as db:
        db.execute("UPDATE item SET first_seen_at='2000-01-01T00:00:00Z'")


def test_items_published_while_studio_watched_are_not_backfilled(studio: Studio) -> None:
    studio.news.refresh()
    assert all(item.backfilled for item in studio.news.page().items)
    published = int((NOW + 30) * 1000)
    studio.now += 60
    studio.answer = lambda r: (
        httpx.Response(200, content=bybit_with(url="https://x.test/new", publishTime=published))
        if r.url.host == "api.bybit.com"
        else usual(r)
    )
    studio.news.refresh()
    fresh = next(i for i in studio.news.page().items if i.url == "https://x.test/new")
    assert not fresh.backfilled


def test_a_long_silence_is_recorded_as_a_gap(studio: Studio) -> None:
    studio.news.refresh()
    studio.now += 7200
    studio.answer = lambda r: (
        httpx.Response(
            200,
            content=bybit_with(url="https://x.test/missed", publishTime=int((NOW + 60) * 1000)),
        )
        if r.url.host == "api.bybit.com"
        else usual(r)
    )
    studio.news.refresh()
    missed = next(i for i in studio.news.page().items if i.url == "https://x.test/missed")
    assert missed.backfilled
    assert ("bybit", NOW, NOW + 7200) in studio.news.store.gaps()


def test_a_time_without_a_zone_keeps_only_the_day() -> None:
    body = MONETARY.replace(b" GMT", b"")
    assert all(len(item.published_at) == 10 for item in sources.fed(body))


def test_another_zone_is_converted_to_utc() -> None:
    body = MONETARY.replace(b" GMT", b" -0500")
    assert sources.fed(body)[0].published_at.endswith("T00:00:00Z")


def test_markup_in_a_title_stays_plain_text_and_bad_links_are_dropped() -> None:
    title = "<script>alert(1)</script> <b>Listing</b> of ABCUSDT"
    [found] = sources.bybit(bybit_with(title=title))
    assert "<" not in found.title and found.markets == ["ABCUSDT"]
    assert sources.bybit(bybit_with(url="javascript:alert(1)")) == []


@pytest.mark.parametrize(
    "body",
    [b"<rss><channel>", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>', b"\x00"],
)
def test_broken_or_hostile_xml_is_refused(body: bytes) -> None:
    with pytest.raises(FinThesisError):
        sources.fed(body)


def test_an_empty_feed_is_not_an_error(studio: Studio) -> None:
    assert sources.fed(EMPTY) == []


def fail_bybit(response: httpx.Response | Exception) -> Answer:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.bybit.com":
            return usual(request)
        if isinstance(response, Exception):
            raise response
        return response

    return answer


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.ReadTimeout("slow"), "could not be reached"),
        (httpx.Response(403), "error 403"),
        (httpx.Response(429, headers={"Retry-After": "900"}), "come back later"),
        (httpx.Response(200, content=b"<html>"), "could not read"),
        (httpx.Response(302, headers={"Location": "http://127.0.0.1/x"}), "does not contact"),
    ],
)
def test_one_failing_source_leaves_the_others(
    studio: Studio, response: httpx.Response | Exception, message: str
) -> None:
    studio.answer = fail_bybit(response)
    studio.news.refresh()
    assert message in studio.status("bybit").error
    assert studio.status("fed").error == ""
    assert studio.news.page(source="fed").total == 6


def test_a_failure_waits_longer_and_retry_after_is_obeyed(studio: Studio) -> None:
    studio.answer = fail_bybit(httpx.Response(429, headers={"Retry-After": "900"}))
    studio.news.refresh()
    assert studio.news.store.state("bybit").retry_at == NOW + 900
    before = len(studio.seen)
    studio.now += 600
    with studio.client() as client:
        studio.news.poll(client)
    assert all(r.url.host != "api.bybit.com" for r in studio.seen[before:])


def test_an_unchanged_feed_is_asked_for_conditionally(studio: Studio) -> None:
    studio.news.refresh()

    def unchanged(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match"):
            return httpx.Response(304)
        return usual(request)

    studio.answer = unchanged
    studio.now += 400
    studio.news.refresh()
    assert studio.status("fed").error == ""
    assert studio.news.page().total == 14


def test_requests_carry_no_personal_details(studio: Studio) -> None:
    studio.news.refresh()
    for request in studio.seen:
        assert request.headers["user-agent"] == "FinThesis-Studio/1 (local research feed)"
        assert "authorization" not in request.headers


def test_search_type_market_and_project_filters(studio: Studio) -> None:
    studio.news.refresh()
    assert studio.news.page(kind="Speech").total == 3
    assert studio.news.page(text="fomc statement").total >= 1
    market = studio.news.overview().markets[0]
    assert studio.news.page(market=market).total >= 1
    assert studio.news.page(project="p1").total == 0
    studio.news.follow("p1", market.lower(), True)
    assert {m for i in studio.news.page(project="p1").items for m in i.markets} >= {market}
    studio.news.follow("p1", market, False)
    assert studio.news.overview().follows == []
    with pytest.raises(FinThesisError):
        studio.news.follow("", "<b>", True)


def test_a_switched_off_source_is_not_contacted(studio: Studio) -> None:
    studio.news.switch("bybit", False)
    studio.news.refresh()
    assert all(r.url.host != "api.bybit.com" for r in studio.seen)
    with pytest.raises(FinThesisError):
        studio.news.switch("nope", True)
