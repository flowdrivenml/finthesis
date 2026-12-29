"""Starting from a question: what it needs, what is here, and the notebook it becomes."""

import time
from datetime import date, timedelta
from typing import Any

import pytest

from forge.datastore.store import Store
from forge.getdata import questions
from forge.getdata.targets import DataTarget
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.order import ItemQuestion, OrderItem, OrderNotebook, Orders, OrderStart
from forge.tests.integration.test_studio_my_rows import context, put
from forge.tests.integration.test_studio_order import (
    BYBIT,
    DERIBIT,
    PERP,
    SPOT,
    World,
    ask,
    checked,
    desk,
    finished,
    lists,
    no_waiting,
)

# Deribit is one of the examples here, so it is switched on for these pretend answers.
pytestmark = pytest.mark.usefixtures("deribit_on")

__all__ = ["context", "lists", "no_waiting"]

FIRST, LAST = date(2025, 3, 1), date(2026, 2, 28)
TARGET = DataTarget(
    source="binance", type="perpetual", category="linear", symbol="BTCUSDT", base="BTC"
)


def have(context: ApplicationContext, data: str, first: date, last: date) -> None:
    days = [str(first + timedelta(days=n)) for n in range((last - first).days + 1)]
    put(Store(context.paths, testing=True), TARGET.dataset(data), *days, type=data)


def asked(orders: Orders, item: OrderItem = PERP) -> dict[str, ItemQuestion]:
    return {one.id: one for one in orders.item(item).questions}


def test_what_a_question_needs_is_said_without_asking_a_source(lists: ApplicationContext) -> None:
    world = World([1, 2, 3])
    orders = desk(lists, world)
    found = asked(orders)
    assert list(found) == ["funding", "busiest", "wild-days"]
    one = found["funding"]
    assert (one.first, one.last, one.interval, one.state) == (FIRST, LAST, "1h", "get")
    assert [(need.kind, need.days, need.here) for need in one.needs] == [
        ("bars", 365, 0),
        ("funding", 365, 0),
    ]
    # Spot pays no funding, and these two have no bars that a question can read.
    assert list(asked(orders, SPOT)) == ["busiest", "wild-days"]
    assert not asked(orders, BYBIT) and not asked(orders, DERIBIT)
    assert world.asked == 0


def test_some_days_every_day_and_finer_bars(lists: ApplicationContext) -> None:
    orders = desk(lists, World([]))
    have(lists, "bars-1h", date(2026, 2, 1), LAST)
    found = asked(orders)
    # 28 days are enough for the hours, and too few for wild days.
    assert (found["busiest"].state, found["wild-days"].state) == ("some", "get")
    assert found["busiest"].needs[0].here == 28
    # A year of minutes is here, so nothing has to be downloaded.
    have(lists, "bars-1m", FIRST, LAST)
    found = asked(orders)
    assert (found["busiest"].state, found["busiest"].interval) == ("ready", "1m")
    assert found["wild-days"].state == "ready"
    # Bars alone do not answer the one about funding.
    assert found["funding"].state == "get"
    have(lists, "funding", FIRST, LAST)
    assert asked(orders)["funding"].state == "ready"


def notebook_of(orders: Orders, one: ItemQuestion, project: str, **more: Any) -> str:
    values: dict[str, Any] = {
        **{"items": [PERP], "kinds": [need.kind for need in one.needs]},
        **{"first": one.first, "last": one.last, "interval": one.interval},
        **{"project": project, "question": one.id},
        **more,
    }
    return orders.notebook(OrderNotebook(**values)).notebook


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_the_notebook_opens_with_the_days_that_are_here(
    lists: ApplicationContext, editor: str
) -> None:
    world = World([])
    orders = desk(lists, world)
    have(lists, "bars-1h", date(2026, 1, 1), LAST)
    project = projects.initialize(lists.paths, "ideas")
    one = asked(orders)["busiest"]
    name = notebook_of(orders, one, project.id, editor=editor)
    assert name.startswith("busiest-binance-btcusdt")
    text = (project.directory / "notebooks" / name).read_text()
    assert one.ask in text and "What this does not show" in text
    # Making it twice keeps the first.
    assert notebook_of(orders, one, project.id, editor=editor) != name
    assert world.asked == 0


def test_what_cannot_be_made_is_said(lists: ApplicationContext) -> None:
    orders = desk(lists, World([]))
    have(lists, "bars-1h", FIRST, LAST)
    project = projects.initialize(lists.paths, "ideas")
    found = asked(orders)
    with pytest.raises(FinThesisError, match="needs funding rates, and there are none"):
        notebook_of(orders, found["funding"], project.id)
    with pytest.raises(FinThesisError, match="no such question"):
        notebook_of(orders, found["busiest"], project.id, question="rich-quickly")
    assert not list((project.directory / "notebooks").glob("*rich*"))


def test_the_download_ends_with_the_question(lists: ApplicationContext) -> None:
    """The queue makes it as it makes every other notebook. Trades stand in for bars."""
    world = World([1, 2, 3])
    orders = desk(lists, world)
    project = projects.initialize(lists.paths, "ideas")
    check = checked(orders, ask(SPOT))
    orders.start(OrderStart(id=check.id, then="notebook", project=project.id, question="busiest"))
    job = finished(orders)
    # The files are kept, and the reason why there is no notebook is said.
    assert job.question == "busiest" and job.parts[0].state == "done"
    assert not job.notebook and "This question needs bars" in job.message
    with pytest.raises(FinThesisError, match="no such question"):
        orders.start(
            OrderStart(id=check.id, then="notebook", project=project.id, question="nothing")
        )
    # Without a notebook there is nothing to ask.
    again = orders.start(OrderStart(id=checked(orders, ask(SPOT)).id, question="busiest"))
    assert again.question == ""


def test_opening_the_details_stays_quick(lists: ApplicationContext) -> None:
    orders = desk(lists, World([]))
    for step in questions.STEPS:
        have(lists, f"bars-{step}", FIRST, LAST)
    have(lists, "funding", FIRST, LAST)
    orders.item(PERP)
    began = time.monotonic()
    orders.item(PERP)
    assert time.monotonic() - began < 1
