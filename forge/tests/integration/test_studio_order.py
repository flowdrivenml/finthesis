"""The panel behind every Get button, with invented sources and recorded lists."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from forge.datastore.store import Store
from forge.getdata import engine
from forge.getdata.jobs import GetJob, Queue
from forge.instruments.alpaca import Key
from forge.instruments.browse import Saved
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import get_data, holdings, order
from forge.studio.my_rows import MyDays
from forge.studio.order import OrderAsk, OrderCheck, OrderItem, OrderNotebook, Orders, OrderStart
from forge.tests.integration.test_studio_alpaca import FAST, KEY, SECRET
from forge.tests.integration.test_studio_my_rows import context, put
from forge.tests.unit.getdata.test_engine import TODAY, Binance, no_waiting
from forge.tests.unit.instruments import exchange_answers

# Deribit is one of the examples here, so it is switched on for these pretend answers.
pytestmark = pytest.mark.usefixtures("deribit_on")

__all__ = ["context", "no_waiting"]

SPOT = OrderItem(exchange="binance", section="spot", symbol="BTCUSDT")
PERP = OrderItem(exchange="binance", section="usdm", symbol="BTCUSDT")
BYBIT = OrderItem(exchange="bybit", section="linear", symbol="BTCUSDT")
GATE = OrderItem(exchange="gateio", section="spot", symbol="BTC_USDT")
DERIBIT = OrderItem(exchange="deribit", section="future", symbol="BTC-PERPETUAL")


def day(number: int) -> date:
    return date(2026, 3, number)


type Answer = Callable[[httpx.Request], Awaitable[httpx.Response]]


class World:
    """Binance as invented files; every other source answers as told."""

    def __init__(self, days: list[int]) -> None:
        self.binance = Binance([])
        for number in days:
            self.binance.put(number, "100", "BTCUSDT")
        self.others: Answer = self.offline
        self.asked = 0

    async def offline(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked += 1
        if "binance" in request.url.host or "s3-ap-northeast-1" in request.url.host:
            return self.binance(request)
        return await self.others(request)


@pytest.fixture
def lists(context: ApplicationContext) -> ApplicationContext:
    names = ("binance", "bybit", "okx", "gateio", "deribit", "hyperliquid")
    asyncio.run(exchange_answers.run(context.paths.data_root, *names))
    return context


def desk(context: ApplicationContext, world: World, *, key: bool = True) -> Orders:
    def store() -> Store:
        return Store(context.paths, testing=True)

    queue = Queue(
        context.paths.data_root,
        store,
        folder="downloads-testing",
        transport=httpx.MockTransport(world),
        alpaca_key=lambda: Key(KEY, SECRET) if key else None,
        notebook=get_data.make_notebook(context, store),
        used=get_data.note_use(context, store),
        today=TODAY,
        settings=FAST,
    )
    return Orders(context, queue)


def ask(*items: OrderItem, first: int = 1, last: int = 3, **more: Any) -> OrderAsk:
    values: dict[str, Any] = {"kinds": ["trades"], **more}
    return OrderAsk(items=list(items), first=day(first), last=day(last), **values)


def checked(orders: Orders, wanted: OrderAsk) -> OrderCheck:
    found = orders.check(wanted)
    for _ in range(500):
        if found.state != "running":
            return found
        time.sleep(0.01)
        found = orders.checked(found.id)
    raise AssertionError("The check did not end.")


def finished(orders: Orders) -> GetJob:
    orders.downloads.wait()
    return orders.downloads.jobs()[-1]


def test_choosing_asks_nobody(lists: ApplicationContext) -> None:
    world = World([1, 2, 3])
    orders = desk(lists, world)
    plan = orders.plan(ask(SPOT, PERP, BYBIT, DERIBIT, kinds=["trades", "funding", "quotes"]))
    assert plan.items[0].label == "BTC/USDT spot, Binance"
    assert plan.without == ["BTC-PERPETUAL"]
    # Only kinds that one of them has, in the order of Get data.
    names = [kind.id for kind in plan.kinds]
    assert names == [
        *("bars", "mark-index", "trades", "quotes", "order-book", "funding", "open-interest"),
    ]
    lines = {(line.item, line.kind): line for line in plan.lines}
    assert lines[0, "trades"].state == "get" and lines[0, "trades"].wanted == 3
    assert lines[0, "funding"].why == "Not available for this one"
    assert lines[1, "funding"].note.startswith("Whole months only")
    assert lines[1, "trades"].note == "Published about 2 days late."
    # Spot files do not come late.
    assert lines[0, "trades"].note == ""
    assert lines[1, "quotes"].note == "May 2023 to Mar 2024 only."
    assert "kind=trades" in plan.more and "also=quotes%2Cfunding" in plan.more
    for item in (SPOT, DERIBIT, OrderItem(exchange="hyperliquid", section="perp", symbol="BTC")):
        orders.item(item)
    holdings.crypto_keys(orders.index(), Saved(lists.paths.data_root).snapshot().rows)
    assert world.asked == 0


def test_the_size_then_the_same_order_as_get_data(lists: ApplicationContext) -> None:
    world = World([1, 2, 3])
    orders = desk(lists, world)
    wanted = ask(SPOT, PERP, kinds=["trades", "bars"])
    check = checked(orders, wanted)
    trades = check.lines[1]
    assert (trades.kind, trades.size, trades.days, trades.exact) == ("trades", "known", 3, True)
    assert trades.bytes == sum(len(body) for body in world.binance.files.values())
    assert check.state == "done" and check.fits and not check.unknown
    # Looking downloaded nothing.
    assert not [url for url in world.binance.asked if url.endswith(".zip")]

    app = FastAPI()
    others = desk(lists, World([]))
    app.include_router(get_data.router(lists, others.downloads))
    targets = [one.target.model_dump(mode="json") for one in orders.chosen(wanted.items)]
    body = {
        **{"source": "binance", "targets": targets, "kinds": ["trades", "bars"]},
        **{"first": "2026-03-01", "last": "2026-03-03"},
    }

    async def page() -> GetJob:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return GetJob.model_validate((await client.post("/get-data/queue", json=body)).json())

    asked = asyncio.run(page())
    others.downloads.wait()
    ordered = orders.start(OrderStart(id=check.id))
    same = ("source", "first", "last", "only", "one_day", "then")
    assert [getattr(ordered, name) for name in same] == [getattr(asked, name) for name in same]
    kept = {"target", "kind", "data"}
    assert [p.model_dump(include=kept) for p in ordered.parts] == [
        p.model_dump(include=kept) for p in asked.parts
    ]
    assert finished(orders).state == "done"


def test_days_that_are_here(lists: ApplicationContext) -> None:
    world = World([1, 2, 3, 4])
    orders = desk(lists, world)
    check = checked(orders, ask(SPOT, last=2))
    orders.start(OrderStart(id=check.id))
    assert finished(orders).state == "done"
    line = orders.plan(ask(SPOT, last=4)).lines[0]
    assert (line.state, line.here, line.wanted) == ("get", 2, 4)
    # Only what is not here is counted.
    more = checked(orders, ask(SPOT, last=4)).lines[0]
    assert more.bytes == sum(len(world.binance.files[f]) for f in list(world.binance.files)[2:])
    assert more.days == 4
    assert orders.plan(ask(SPOT, last=2)).lines[0].state == "here"
    # The same symbol in another section is another market.
    assert orders.plan(ask(PERP, last=2)).lines[0].here == 0
    index, rows = orders.index(), Saved(lists.paths.data_root).snapshot().rows
    assert holdings.crypto_keys(index, rows) == {("binance", "spot", "BTCUSDT")}
    here = orders.item(SPOT).here
    assert [(h.id, h.kind, h.first, h.last) for h in here] == [
        ("raw/binance/spot/btcusdt/trades", "trades", day(1), day(2))
    ]


def test_what_is_here_opens_in_a_notebook_without_asking(lists: ApplicationContext) -> None:
    world = World([1, 2])
    orders = desk(lists, world)
    orders.start(OrderStart(id=checked(orders, ask(SPOT, last=2)).id))
    assert finished(orders).state == "done"
    project = projects.initialize(lists.paths, "ideas")
    world.asked = 0
    wanted = OrderNotebook(**ask(SPOT, last=2).model_dump(), project=project.id, editor="jupyter")
    made = orders.notebook(wanted)
    assert "btcusdt" in (project.directory / "notebooks" / made.notebook).read_text().lower()
    assert world.asked == 0
    with pytest.raises(FinThesisError, match="not here yet"):
        orders.notebook(wanted.model_copy(update={"last": day(3)}))


def test_one_that_fails_does_not_stop_the_others(lists: ApplicationContext) -> None:
    world = World([1, 2, 3])
    orders = desk(lists, world)
    project = projects.initialize(lists.paths, "ideas")
    check = checked(orders, ask(SPOT, BYBIT))
    assert [line.size for line in check.lines] == ["known", "unknown"]
    assert "Bybit could not be asked" in check.lines[1].said
    assert (check.unknown, check.state) == (1, "done")
    orders.start(OrderStart(id=check.id, then="notebook", project=project.id))
    job = finished(orders)
    assert [part.state for part in job.parts] == ["done", "failed"]
    # One order of two sources makes one notebook, of what arrived.
    assert job.sources == ["binance", "bybit"] and job.notebook
    world.binance.asked.clear()
    orders.downloads.resume(job.id)
    finished(orders)
    # Only the failed one is tried again.
    assert world.binance.asked == []


def test_a_slow_source_holds_up_only_itself_and_can_be_stopped(
    lists: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World([1, 2, 3])

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(500)

    world.others = slow
    orders = desk(lists, world)
    check = orders.check(ask(BYBIT, SPOT))
    for _ in range(300):
        if orders.checked(check.id).lines[1].size == "known":
            break
        time.sleep(0.01)
    waiting = orders.checked(check.id)
    assert (waiting.state, waiting.lines[0].size, waiting.lines[1].size) == (
        *("running", "asking", "known"),
    )
    with pytest.raises(FinThesisError, match="Check the size first"):
        orders.start(OrderStart(id=check.id))
    started = time.monotonic()
    stopped = orders.stop(check.id)
    assert stopped.state == "stopped" and time.monotonic() - started < 5
    assert orders.downloads.jobs() == []
    monkeypatch.setattr(order, "_PATIENCE", 0.05)
    late = checked(orders, ask(BYBIT, SPOT))
    assert [line.size for line in late.lines] == ["unknown", "known"]
    assert late.lines[0].said == "Bybit did not answer in time"


def test_one_day_is_the_newest_there_is(lists: ApplicationContext) -> None:
    orders = desk(lists, World([1, 2, 6]))
    wanted = ask(SPOT, first=9, last=9, one_day=True)
    assert orders.plan(wanted).days == 1
    line = checked(orders, wanted).lines[0]
    assert (line.size, line.days, line.newest) == ("known", 1, day(6))
    check = checked(orders, wanted)
    orders.start(OrderStart(id=check.id))
    job = finished(orders)
    assert (job.state, job.files) == ("done", 1)


def test_the_dates(lists: ApplicationContext) -> None:
    orders = desk(lists, World([]))

    def said(first: date, last: date) -> tuple[str, int]:
        plan = orders.plan(OrderAsk(items=[SPOT], kinds=["trades"], first=first, last=last))
        return plan.problem, plan.days

    assert said(day(3), day(1)) == ("The first day must come before the last.", 0)
    assert said(day(10), day(12)) == ("Choose days that are already over.", 0)
    # Today is not over, so it does not count.
    assert said(day(9), day(10)) == ("", 1)
    assert said(date(2024, 2, 28), date(2024, 3, 1)) == ("", 3)
    assert said(date(2025, 2, 28), date(2025, 3, 1)) == ("", 2)
    with pytest.raises(FinThesisError, match="must come before"):
        orders.check(ask(SPOT, first=3, last=1))
    only = [MyDays(first=day(2), last=day(2)), MyDays(first=day(5), last=day(6))]
    assert orders.plan(ask(SPOT, first=2, last=6, days=only)).days == 3


def test_what_the_sources_do_not_have(lists: ApplicationContext) -> None:
    orders = desk(lists, World([8]))
    check = checked(orders, ask(SPOT))
    assert (check.lines[0].size, check.bytes) == ("nothing", 0)
    assert check.lines[0].said == "Binance has no files for these days"
    with pytest.raises(FinThesisError, match="nothing for these days"):
        orders.start(OrderStart(id=check.id))
    with pytest.raises(FinThesisError, match="No source here"):
        orders.check(ask(SPOT, kinds=["funding"]))
    plan = orders.plan(ask(DERIBIT))
    assert plan.without == ["BTC-PERPETUAL"] and not plan.kinds


def test_the_disk_and_the_most_at_once(
    lists: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    orders = desk(lists, World([1, 2, 3]))

    def nearly_full(_: Path) -> int:
        return engine.KEEP_FREE + 10

    monkeypatch.setattr(order, "free_space", nearly_full)
    check = checked(orders, ask(SPOT))
    assert not check.fits
    with pytest.raises(FinThesisError, match="does not fit"):
        orders.start(OrderStart(id=check.id))
    many = [SPOT.model_copy(update={"symbol": f"A{n}"}) for n in range(21)]
    with pytest.raises(FinThesisError, match="at most 20"):
        orders.plan(ask(*many))


def test_a_dataset_of_my_data_is_asked_for_by_its_name(lists: ApplicationContext) -> None:
    orders = desk(lists, World([1, 2, 3]))
    orders.start(OrderStart(id=checked(orders, ask(SPOT, last=1)).id))
    assert finished(orders).state == "done"
    item = OrderItem(dataset="binance/spot/btcusdt/trades")
    plan = orders.plan(ask(item))
    assert plan.items[0].label == "BTC/USDT spot, Binance"
    assert (plan.lines[0].here, plan.lines[0].wanted) == (1, 3)


def test_alpaca_needs_a_key(lists: ApplicationContext) -> None:
    from forge.tests.integration.test_studio_my_dataset import AAPL

    store = Store(lists.paths, testing=True)
    put(
        *(store, "alpaca/stock/aapl/bars-1d", "2026-03-02"),
        type="bars-1d",
        source="alpaca",
        market=AAPL.market(),  # pyright: ignore[reportArgumentType]
    )
    item = OrderItem(dataset="alpaca/stock/aapl/bars-1d")
    orders = desk(lists, World([]), key=False)
    line = orders.plan(ask(item, kinds=["bars"])).lines[0]
    assert (line.state, line.why) == ("key", "Needs your own free Alpaca key")
    assert desk(lists, World([])).plan(ask(item, kinds=["bars"])).lines[0].state == "get"
