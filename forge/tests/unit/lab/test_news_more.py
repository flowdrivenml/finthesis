"""Saved datasets, price candles, own feeds, FRED and Binance. No network."""

import ast
import json
import stat
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from forge.lab.news import binance, dataset, fred, notebook, own, prices
from forge.lab.news.keys import Keys
from forge.lab.news.models import Found, Item
from forge.lab.news.service import News
from forge.shared.errors import FinThesisError

NOW = datetime(2026, 3, 10, 12, tzinfo=UTC).timestamp()
pa: Any = import_module("pyarrow")
SECRET = "s3cr3tvalue"
RSS = b"""<rss version="2.0"><channel><title>My blog</title>
<item><title>About ABCUSDT</title><link>https://blog.test/a</link>
<pubDate>Tue, 10 Mar 2026 09:00:00 +0200</pubDate></item>
<item><title>No date</title><link>https://blog.test/b</link></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom blog</title>
<entry><title>A day only</title><link href="https://blog.test/c"/><updated>2026-03-09</updated></entry>
</feed>"""


def item(identity: str, published: str, **values: Any) -> Item:
    base: dict[str, Any] = {
        "source": "bybit",
        "source_id": identity,
        "published_at": published,
        "first_seen_at": "2026-03-10T09:00:30Z",
        "type": "Listing",
        "title": "Listing of ABCUSDT",
        "url": "https://x.test/" + identity,
        "markets": ["ABCUSDT"],
        "backfilled": False,
    }
    return Item.model_validate(base | values)


def answering(status: int, **values: Any) -> Any:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, **values)

    return answer


def resolving(address: str, inside: str = "") -> Any:
    def lookup(host: str) -> list[str]:
        return [inside if inside and host == "inside.test" else address]

    return lookup


def news(tmp_path: Path, handler: Any = None, **values: Any) -> News:
    answer: Any = handler or answering(200, content=RSS)
    return News(
        tmp_path / "news",
        sources=(),
        client=lambda: httpx.Client(transport=httpx.MockTransport(answer)),
        clock=lambda: NOW,
        keys=Keys(tmp_path / "config" / "keys.json"),
        lookup=resolving("93.184.216.34"),
        **values,
    )


def test_a_saved_dataset_keeps_both_times_and_is_never_replaced(tmp_path: Path) -> None:
    root = dataset.folder(tmp_path)
    rows = [
        item("1", "2026-03-10T09:00:00Z"),
        item("2", "2026-03-08", type="Speech", markets=[], backfilled=True),
    ]
    manifest = dataset.save(
        root,
        "mine",
        rows,
        filters={"type": "Listing"},
        gaps=[("bybit", NOW - 90_000, NOW - 80_000), ("okx", NOW - 90_000, NOW - 80_000)],
    )
    assert manifest["rows"] == 2 and manifest["backfilled_rows"] == 1
    assert manifest["period"] == {"start": "2026-03-08", "end": "2026-03-10T09:00:00Z"}
    assert [gap["source"] for gap in manifest["gaps"]] == ["bybit"]
    loaded = dataset.load_news("mine", data_root=tmp_path)
    assert loaded["published_at"].to_list()[1] is None
    assert loaded["published_date"].to_list()[1].isoformat() == "2026-03-08"
    assert loaded["first_seen_at"].to_list()[0] == datetime(2026, 3, 10, 9, 0, 30, tzinfo=UTC)
    assert dataset.news_info("mine", data_root=tmp_path) == manifest
    assert dataset.manifests(root) == [manifest]
    with pytest.raises(FinThesisError, match="already exists"):
        dataset.save(root, "mine", rows, filters={}, gaps=[])
    for bad in ("../x", "", "a/b"):
        with pytest.raises(FinThesisError):
            dataset.save(root, bad, rows, filters={}, gaps=[])
        with pytest.raises(FinThesisError):
            dataset.load_news(bad, data_root=tmp_path)


def batch(rows: list[tuple[int, float]]) -> Any:
    return pa.record_batch(
        {
            "event_timestamp_ns": pa.array([t * prices.SECOND for t, _ in rows], pa.int64()),
            "price": pa.array([p for _, p in rows], pa.float64()),
        }
    )


def test_candles_are_right_across_unordered_batches() -> None:
    found = prices.candles([batch([(70, 9.0), (119, 11.0)]), batch([(10, 5.0), (61, 7.0)])], 60)
    assert [(c.time, c.open, c.high, c.low, c.close) for c in found] == [
        (0, 5.0, 5.0, 5.0, 5.0),
        (60, 7.0, 11.0, 7.0, 11.0),
    ]


def test_price_moves_use_the_chosen_time_and_skip_what_is_not_covered() -> None:
    start = int(NOW)
    ticks = [(start, 100.0), (start + 3600, 110.0)]

    def trades(symbol: str, a: int, b: int) -> Any:
        rows = [(t, p) for t, p in ticks if a <= t * prices.SECOND < b]
        return [("bybit", batch(rows))] if symbol == "ABCUSDT" and rows else []

    events = [
        {
            "markets": ["ABCUSDT", "NONE"],
            "title": "x",
            "first_seen_at": datetime.fromtimestamp(NOW, UTC),
        },
        {"markets": ["ABCUSDT"], "title": "y", "first_seen_at": None},
    ]
    [row] = prices.moves(events, "first_seen_at", trades=trades)
    assert row["exchange"] == "bybit" and row["after_24h_percent"] is None
    assert round(row["after_1h_percent"], 6) == 10.0


def test_the_notebook_is_valid_python_in_both_formats() -> None:
    marimo = notebook._marimo("mine")  # pyright: ignore[reportPrivateUsage]
    ast.parse(marimo)
    jupyter = json.loads(notebook._jupyter("mine"))  # pyright: ignore[reportPrivateUsage]
    code = "\n".join(c["source"] for c in jupyter["cells"] if c["cell_type"] == "code")
    ast.parse(code)
    assert 'TIME = "first_seen_at"' in code and "possibly too optimistic" in code


def test_own_feeds_are_previewed_then_collected(tmp_path: Path) -> None:
    service = news(tmp_path)
    preview = service.preview_feed("https://blog.test/feed")
    assert (preview.title, preview.count, preview.titles) == ("My blog", 1, ["About ABCUSDT"])
    assert service.overview().feeds == []
    service.add_feed("https://blog.test/feed", "Mine")
    service.refresh()
    [found] = service.page().items
    assert found.published_at == "2026-03-10T07:00:00Z" and found.markets == ["ABCUSDT"]
    service.remove_feed(service.overview().feeds[0].id)
    assert service.overview().feeds == []
    assert own.read(ATOM)[1][0].published_at == "2026-03-09"


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.8", "169.254.169.254", "::1"])
def test_a_feed_on_a_private_address_is_refused(tmp_path: Path, address: str) -> None:
    service = news(tmp_path)
    service.lookup = resolving(address)
    with pytest.raises(FinThesisError, match="does not read addresses"):
        service.preview_feed("https://sneaky.test/feed")


def test_a_redirect_to_a_private_address_is_refused(tmp_path: Path) -> None:
    service = news(tmp_path, answering(302, headers={"Location": "https://inside.test/x"}))
    service.lookup = resolving("93.184.216.34", "192.168.1.1")
    with pytest.raises(FinThesisError, match="does not read addresses"):
        service.preview_feed("https://outside.test/feed")


def test_opml_round_trip(tmp_path: Path) -> None:
    service = news(tmp_path)
    assert (
        service.import_feeds(
            '<opml version="2.0"><body><outline text="A &amp; B" xmlUrl="https://a.test/f"/>'
            '<outline xmlUrl="http://plain.test/f"/></body></opml>'
        ).added
        == 1
    )
    assert own.opml_read(service.export_feeds().encode()) == [("https://a.test/f", "A & B")]
    with pytest.raises(FinThesisError):
        service.import_feeds("<rss/>")


def test_keys_are_owner_only_and_never_handed_back(tmp_path: Path) -> None:
    service = news(tmp_path)
    service.set_keys({"binance_key": "abc123", "binance_secret": SECRET})
    path = tmp_path / "config" / "keys.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    shown = service.overview()
    assert [s.has_key for s in shown.keyed] == [False, True]
    assert SECRET not in shown.model_dump_json() + service.export_feeds()
    with pytest.raises(FinThesisError) as caught:
        service.set_keys({"fred": "has space"})
    assert "has space" not in str(caught.value)
    service.set_keys({"binance_key": "", "binance_secret": ""})
    assert not any(s.has_key for s in service.overview().keyed)


def test_fred_dates_are_dates_only_and_the_key_stays_out_of_errors(tmp_path: Path) -> None:
    body = {
        "release_dates": [
            {"release_id": 10, "release_name": "Consumer Price Index", "date": "2026-03-12"},
            {"release_id": 99, "release_name": "Something Else", "date": "2026-03-12"},
            {"release_id": 50, "release_name": "Employment Situation", "date": "2026-02-01"},
        ]
    }
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=body)

    service = news(tmp_path, answer)
    service.refresh()
    assert seen == []
    service.set_keys({"fred": SECRET})
    service.refresh()
    assert [(r.date, r.name) for r in service.overview().coming] == [
        ("2026-03-12", "Consumer Price Index")
    ]
    assert service.overview().notice == fred.NOTICE
    refused = news(tmp_path / "other", answering(400))
    refused.set_keys({"fred": SECRET})
    refused.refresh()
    state = refused.overview().keyed[0]
    assert state.error and SECRET not in state.error


def test_binance_address_is_signed_and_the_body_is_dropped() -> None:
    url = binance.address(SECRET, millis=1000, nonce="abc")
    query = parse_qs(urlsplit(url).query)
    assert query["topic"] == ["com_announcement_en"] and len(query["signature"][0]) == 64
    assert SECRET not in url
    message = json.dumps(
        {
            "type": "DATA",
            "data": json.dumps(
                {
                    "catalogName": "Delisting",
                    "publishDate": 1_773_133_200_000,
                    "title": "Binance Will Delist ABCUSDT",
                    "body": "A long article that must not be kept.",
                }
            ),
        }
    )
    found = binance.item(message)
    assert found and (found.type, found.url, found.markets) == ("Delisting", "", ["ABCUSDT"])
    assert "article" not in found.model_dump_json()
    for junk in ("{", '{"type":"COMMAND","data":"SUCCESS"}', '{"type":"DATA","data":"x"}', "[]"):
        assert binance.item(junk) is None


def test_binance_gaps_are_recorded_and_errors_hide_the_address(tmp_path: Path) -> None:
    def listen(key: str, secret: str, receive: Any, stopped: Any) -> None:
        receive(
            Found(
                source_id="1",
                published_at="2026-03-10T11:59:00Z",
                type="Listing",
                title="t",
                url="",
            )
        )
        raise OSError(f"failed for wss://x?signature={secret}")

    service = news(tmp_path, listen=listen)
    service.set_keys({"binance_key": "k", "binance_secret": SECRET})
    service.store.note("binance", service.store.state("binance").__class__(NOW - 7200))
    service._binance()  # pyright: ignore[reportPrivateUsage]
    assert service.page().items[0].source == "binance"
    assert ("binance", NOW - 7200, NOW) in service.store.gaps()
    state = service.overview().keyed[1]
    assert state.error and SECRET not in state.error
