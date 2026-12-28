"""Kalshi with a pretend server: invented questions, markets and prices."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from forge.getdata import engine
from forge.getdata.more import kalshi, rules
from forge.getdata.more.base import Context, held
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError

from .more_sources import context, job, queue, run

MARKET = SourceTarget(source="kalshi", type="event", symbol="KXRAIN-26MAR-YES", base="KXRAIN")
MARCH_2 = date(2026, 3, 2)


def seconds(day: date, hour: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp())


def iso(moment: int) -> str:
    return datetime.fromtimestamp(moment, UTC).isoformat().replace("+00:00", "Z")


def trade(number: int, moment: int) -> dict[str, object]:
    return {
        "trade_id": f"t{number}",
        "created_time": iso(moment),
        "yes_price_dollars": "0.5600",
        "count_fp": "10.00",
        "taker_side": "yes",
    }


class Kalshi:
    def __init__(self) -> None:
        self.asked: list[str] = []
        # Two trades at the same moment, one on each side of a later cutoff.
        noon = seconds(MARCH_2, 12)
        self.trades = [trade(1, noon), trade(2, noon), trade(3, noon + 60)]
        self.cutoff = 0
        # Move the cutoff after this many cutoff answers.
        self.moves_after = 0
        self.cutoffs = 0
        self.result = ""
        self.empty = False

    def market(self) -> dict[str, object]:
        return {
            "ticker": MARKET.symbol,
            "event_ticker": "KXRAIN-26MAR",
            "title": "Will it rain in Nowhere in March?",
            "yes_sub_title": "Yes, it rains",
            "open_time": "2026-03-01T00:00:00Z",
            "close_time": "2026-03-04T00:00:00Z",
            "result": self.result,
            **({"settlement_ts": "2026-03-04T01:00:00Z"} if self.result else {}),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "external-api.kalshi.com" and request.method == "GET"
        path = request.url.path.removeprefix("/trade-api/v2")
        query = request.url.params
        self.asked.append(path)
        if path == "/series":
            series = [{"ticker": "KXRAIN", "title": "Rain in Nowhere", "tags": ["weather"]}]
            return httpx.Response(200, json={"series": series})
        if path == "/events":
            event = {"event_ticker": "KXRAIN-26MAR", "title": "Will it rain in Nowhere in March?"}
            return httpx.Response(200, json={"events": [event | {"markets": [self.market()]}]})
        if path == "/historical/markets":
            return httpx.Response(200, json={"markets": []})
        if path == "/historical/cutoff":
            self.cutoffs += 1
            if self.moves_after and self.cutoffs > self.moves_after:
                self.cutoff = seconds(MARCH_2, 13)
            said = iso(self.cutoff)
            return httpx.Response(200, json={"trades_created_ts": said, "market_settled_ts": said})
        if path == f"/markets/{MARKET.symbol}":
            return httpx.Response(200, json={"market": self.market()})
        if path.endswith("/candlesticks"):
            older = path.startswith("/historical")
            # Nothing has moved to the older place unless the cutoff has passed the market.
            if older != bool(self.cutoff):
                return httpx.Response(404, json={})
            end = seconds(MARCH_2, 13)
            part = {"close" if older else "close_dollars": "0.5600"}
            bar = {"end_period_ts": end, "price": part, "yes_bid": part, "yes_ask": part}
            bar["volume" if older else "volume_fp"] = "10.00"
            inside = int(query["start_ts"]) <= end <= int(query["end_ts"])
            rows = [bar] if inside and not self.empty else []
            return httpx.Response(200, json={"candlesticks": rows})
        older = path == "/historical/trades"
        assert older or path == "/markets/trades"
        rows = [
            t
            for t in self.trades
            if (datetime.fromisoformat(str(t["created_time"])).timestamp() < self.cutoff) == older
            and not self.empty
        ]
        at = int(query.get("cursor") or 0)
        cursor = str(at + 2) if at + 2 < len(rows) else ""
        return httpx.Response(200, json={"trades": rows[at : at + 2], "cursor": cursor})


def ready(root: Path, server: Kalshi) -> Context:
    ctx = context(root, httpx.MockTransport(server))
    rules.accept(ctx.downloads, kalshi.RULES, kalshi.RULES.version)
    return ctx


def answers(ctx: Context, name: str, field: str) -> list[dict[str, object]]:
    return [
        row
        for file in engine.held_files(ctx.data, name)
        if not str(file["key"]).endswith("market")
        for row in json.loads(Path(str(file["path"])).read_bytes())[field]
    ]


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kalshi, "PACE", 1000.0)


def test_without_the_rule_nothing_at_all_is_asked(tmp_path: Path) -> None:
    server = Kalshi()
    ctx = context(tmp_path, httpx.MockTransport(server))
    import asyncio

    with pytest.raises(FinThesisError, match="accept the rules"):
        asyncio.run(kalshi.search(ctx, "trades", "rain"))
    with pytest.raises(FinThesisError, match="accept the rules"):
        run(ctx, MARKET, "trades", MARCH_2, MARCH_2)
    downloads = queue(ctx)
    started = downloads.add(job(MARKET, "trades", MARCH_2, MARCH_2))
    downloads.wait()
    downloads.resume(started.id, confirmed=True)
    downloads.wait()
    assert downloads.jobs()[0].state == "failed" and not server.asked


def test_taking_the_yes_back_stops_the_next_request(tmp_path: Path) -> None:
    server = Kalshi()
    ctx = ready(tmp_path, server)

    def taken_back(request: httpx.Request) -> httpx.Response:
        rules.withdraw(ctx.downloads, kalshi.RULES)
        return server(request)

    ctx.transport = httpx.MockTransport(taken_back)
    with pytest.raises(FinThesisError, match="accept the rules"):
        run(ctx, MARKET, "trades", MARCH_2, MARCH_2)
    assert server.asked == ["/historical/cutoff"]


@pytest.mark.parametrize("moves_after", [0, 1])
def test_no_trade_is_lost_when_the_cutoff_moves(tmp_path: Path, moves_after: int) -> None:
    server = Kalshi()
    server.moves_after = moves_after + 1 if moves_after else 0
    ctx = ready(tmp_path, server)
    run(ctx, MARKET, "trades", MARCH_2, MARCH_2)
    assert server.asked[0] == "/historical/cutoff"
    found = answers(ctx, MARKET.dataset("trades"), "trades")
    assert {row["trade_id"] for row in found} == {"t1", "t2", "t3"}
    assert {row["yes_price_dollars"] for row in found} == {"0.5600"}


def test_bars_come_from_whichever_place_has_them(tmp_path: Path) -> None:
    server = Kalshi()
    server.cutoff, server.result = seconds(date(2026, 3, 9)), "yes"
    ctx = ready(tmp_path, server)
    done = run(ctx, MARKET, "bars-1h", MARCH_2, date(2026, 3, 6))
    assert done.days == 5 and "result: yes" in done.message
    name = MARKET.dataset("bars-1h")
    assert [b["volume"] for b in answers(ctx, name, "candlesticks")] == ["10.00"]
    # It has ended: the days after it closed are complete, and nothing is asked again.
    assert held(ctx, name) == {MARCH_2 + timedelta(days=n) for n in range(5)}
    server.asked.clear()
    assert (
        run(ctx, MARKET, "bars-1h", MARCH_2, date(2026, 3, 6)).message == "You already have this."
    )
    assert not server.asked


def test_an_empty_market_says_so(tmp_path: Path) -> None:
    server = Kalshi()
    server.empty = True
    done = run(ready(tmp_path, server), MARKET, "bars-1d", MARCH_2, MARCH_2)
    assert "No price or trade in these days." in done.message


def test_search_gives_the_question_and_its_markets(tmp_path: Path) -> None:
    server = Kalshi()
    server.result = "no"
    import asyncio

    (found,) = asyncio.run(kalshi.search(ready(tmp_path, server), "trades", "rain weather"))
    assert found.group == "Will it rain in Nowhere in March?"
    assert found.note == "closed 2026-03-04, result: no" and found.base == "KXRAIN"
