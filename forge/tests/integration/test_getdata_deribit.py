"""Deribit against a pretend server: invented trades, many in one millisecond."""

import json
import random
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.getdata import engine, notebook
from forge.getdata.more import deribit
from forge.getdata.targets import SourceTarget
from forge.shared import switched_off
from forge.shared.errors import FinThesisError
from forge.tests.unit.getdata.more_sources import context, paths_of, run

FIRST, LAST = date(2026, 3, 2), date(2026, 3, 3)


def target(symbol: str, kind: str = "perpetual", venue: str = "btc_futures") -> SourceTarget:
    return SourceTarget.model_validate(
        {
            "source": "deribit",
            "venue": venue,
            "type": kind,
            "symbol": symbol,
            "base": "BTC",
            "quote": "USD",
        }
    )


@pytest.fixture(autouse=True)
def switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The code is kept while Deribit is off, so it is still checked, on pretend answers."""
    monkeypatch.setattr(switched_off, "OFF", {})


def ms(day: date, second: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() + second) * 1000


# 2,500 trades on the first day, 1,800 of them in one millisecond, then 40 the next.
TRADES: list[dict[str, Any]] = [
    {"trade_seq": n, "trade_id": str(n), "price": 100.5, "amount": 10.0, "direction": "buy",
     "timestamp": ms(FIRST, 0 if n <= 1800 else n) if n <= 2500 else ms(LAST, n)}
    for n in range(1, 2541)
]  # fmt: skip


class Pretend:
    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []

    def result(self, method: str, asked: httpx.QueryParams) -> object:
        start, end = int(asked.get("start_timestamp", 0)), int(asked.get("end_timestamp", 0))
        if method == "get_last_trades_by_instrument_and_time":
            found = [t for t in TRADES if start <= t["timestamp"] <= end][: int(asked["count"])]
            return {"trades": found, "has_more": True}
        if method == "get_last_trades_by_instrument":
            low, high = int(asked["start_seq"]), int(asked["end_seq"])
            found = [t for t in TRADES if low <= t["trade_seq"] <= high]
            # Within a millisecond Deribit answers in no fixed order.
            random.Random(low).shuffle(found)
            return {"trades": found, "has_more": False}
        if method == "get_instruments":
            ended = asked["expired"] == "true"
            name = "BTC-4MAR26-60000-C" if ended else "BTC-25DEC26-90000-C"
            return [{"instrument_name": name, "base_currency": "BTC", "quote_currency": "BTC",
                     "is_active": not ended, "expiration_timestamp": ms(LAST)}]  # fmt: skip
        if method == "get_tradingview_chart_data":
            ticks = [start, start + 60_000]
            values = [1.0, 2.0]
            return {"status": "ok", "ticks": ticks, "open": values, "high": values,
                    "low": values, "close": values, "volume": values, "cost": values}  # fmt: skip
        if method == "get_funding_rate_history":
            # Like Deribit, the answer leaves out the start itself.
            row = {"interest_1h": 0.00001, "interest_8h": 0.0001}
            return [row | {"timestamp": t} for t in (ms(FIRST), ms(LAST)) if start < t <= end]
        if method == "get_volatility_index_data":
            # Two pages: the newer half first, then from the continuation back.
            if end > ms(FIRST, 3600):
                return {"data": [[ms(LAST), 50, 51, 49, 50]], "continuation": ms(FIRST, 3600)}
            return {"data": [[ms(FIRST), 48, 52, 47, 50]], "continuation": None}
        assert method == "get_delivery_prices"
        rows = [{"date": str(day), "delivery_price": 100.0} for day in (LAST, FIRST)]
        return {"records_total": 2, "data": rows[int(asked["offset"]) :]}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        assert request.url.host in ("www.deribit.com", "history.deribit.com")
        assert request.method == "GET" and "authorization" not in request.headers
        method = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"result": self.result(method, request.url.params)})


def rows(folder: Path, data: str, first: date, last: date, root: Path) -> list[dict[str, object]]:
    """The notebook's own reader, run as a notebook would."""
    source = notebook.Source(target("BTC-PERPETUAL"), folder, first, last, data)
    text = notebook.content("jupyter", [source])
    cells = json.loads(text)["cells"]
    code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
    end = "day_1" if data == "trades" else f"date({last.year}, {last.month}, {last.day})"
    code += (
        f"\nprint(deribit_rows({str(folder)!r}, {data!r}, day_1, {end}).drop('time').write_json())"
    )
    path = root / "book.py"
    path.write_text(code)
    ran = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_no_trade_is_lost_or_doubled_when_many_share_a_millisecond(tmp_path: Path) -> None:
    fake = Pretend()
    ctx = context(tmp_path, httpx.MockTransport(fake))
    chosen = target("BTC-PERPETUAL")
    progress = run(ctx, chosen, "trades", FIRST, LAST)
    assert progress.message.startswith("2 of 2 days.")
    assert {r.url.host for r in fake.asked} == {"history.deribit.com"}

    name = chosen.dataset("trades")
    for day, expected in ((FIRST, range(1, 2501)), (LAST, range(2501, 2541))):
        found = rows(ctx.data.folder("raw", name), "trades", day, day, tmp_path)
        assert [r["trade_seq"] for r in found] == list(expected)
    # Kept exactly as sent, and nothing is asked again.
    first = paths_of(ctx, name)[0]
    assert json.loads(first.read_bytes())["result"]["trades"]
    fake.asked.clear()
    assert run(ctx, chosen, "trades", FIRST, LAST).message == "You already have this."
    assert not fake.asked


def test_an_empty_day_is_not_counted_as_here(tmp_path: Path) -> None:
    fake = Pretend()
    ctx = context(tmp_path, httpx.MockTransport(fake))
    chosen = target("BTC-PERPETUAL")
    quiet = date(2026, 3, 4)
    with pytest.raises(FinThesisError, match="does not prove"):
        run(ctx, chosen, "trades", quiet, quiet)
    progress = run(ctx, chosen, "trades", LAST, quiet)
    assert "does not prove nothing was traded" in progress.message and progress.days == 1
    fake.asked.clear()
    with pytest.raises(FinThesisError):
        run(ctx, chosen, "trades", quiet, quiet)
    assert fake.asked, "asked again"


def test_stopping_leaves_no_half_day(tmp_path: Path) -> None:
    fake = Pretend()
    ctx = context(tmp_path, httpx.MockTransport(fake))
    ctx.stopped = lambda: len(fake.asked) >= 2
    with pytest.raises(engine.Stopped):
        run(ctx, target("BTC-PERPETUAL"), "trades", FIRST, FIRST)
    assert not paths_of(ctx, target("BTC-PERPETUAL").dataset("trades"))


@pytest.mark.anyio
async def test_ended_options_are_listed_too(tmp_path: Path) -> None:
    fake = Pretend()
    ctx = context(tmp_path, httpx.MockTransport(fake))
    found = await deribit.markets(ctx, "btc_options", "trades")
    assert {(m.symbol, m.type) for m in found} == {
        ("BTC-4MAR26-60000-C", "option"),
        ("BTC-25DEC26-90000-C", "option"),
    }
    assert any(m.note.startswith("expired") for m in found)
    assert [r.url.params["currency"] for r in fake.asked] == ["BTC", "BTC"]
    fake.asked.clear()
    assert [m.symbol for m in await deribit.markets(ctx, "index", "dvol")] == [
        "BTC-DVOL",
        "ETH-DVOL",
    ]
    assert not fake.asked


@pytest.mark.parametrize(
    ("data", "symbol", "count"),
    [
        ("bars-1m", "BTC-PERPETUAL", 2),
        ("funding", "BTC-PERPETUAL", 2),
        ("dvol", "BTC-DVOL", 2),
        ("delivery", "btc_usd", 2),
    ],
)
def test_every_other_kind_is_kept_and_read(
    tmp_path: Path, data: str, symbol: str, count: int
) -> None:
    ctx = context(tmp_path, httpx.MockTransport(Pretend()))
    chosen = target(symbol)
    progress = run(ctx, chosen, data, FIRST, LAST)
    assert progress.message.startswith("2 of 2 days."), progress.message
    folder = ctx.data.folder("raw", chosen.dataset(data))
    assert len(rows(folder, data, FIRST, LAST, tmp_path)) == count
    raw = ctx.data.load(chosen.dataset(data), "raw")
    assert "personal use only" in (raw.terms or "")


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_the_notebook_runs(tmp_path: Path, editor: str) -> None:
    ctx = context(tmp_path, httpx.MockTransport(Pretend()))
    chosen = target("BTC-PERPETUAL")
    run(ctx, chosen, "trades", LAST, LAST)
    source = notebook.Source(
        chosen, ctx.data.folder("raw", chosen.dataset("trades")), LAST, LAST, "trades"
    )
    text = notebook.content(editor, [source])  # pyright: ignore[reportArgumentType]
    assert "personal use only" in text
    if editor == "jupyter":
        cells = json.loads(text)["cells"]
        text = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
        text += "\nprint(trades_1.height)"
    else:
        text += "\nprint(app.run()[1]['trades_1'].height)"
    path = tmp_path / "book.py"
    path.write_text(text)
    ran = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
    assert ran.returncode == 0 and ran.stdout.split()[-1] == "40", ran.stderr
