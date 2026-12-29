"""The Databento page: choose, see the price, buy once.

Opening the page reads this computer only. Databento is asked after a click, and
only ``buy`` can cost money. An order goes on in the background; after Studio
starts again it waits for Continue.
"""

from __future__ import annotations

import asyncio
import shutil
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore.store import Store
from forge.getdata import databento, notebook
from forge.getdata.jobs import Queue
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.get_data import ignore_saved, publish_notebook

_POLL = 10.0


class DatabentoOrder(BaseModel):
    id: str
    market: str
    what: str
    first: date
    last: date
    price: float
    state: databento.State
    message: str
    until: str
    # Studio is working on it now.
    running: bool = False


class DatabentoState(BaseModel):
    connected: bool
    limit: float | None
    orders: list[DatabentoOrder]


class DatabentoMarket(BaseModel):
    code: str
    name: str


class DatabentoMarkets(BaseModel):
    markets: list[DatabentoMarket]


class DatabentoQuote(BaseModel):
    # Empty when there is nothing to buy.
    id: str
    price: float
    first: date
    last: date
    # Further runs of days that are not here, each a purchase of its own.
    later: int
    bytes: int
    free: int
    # Such as "3 Mar: degraded".
    problems: list[str]
    notes: list[str]
    limit: float | None


class DatabentoBuy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(max_length=40)
    # What the button said.
    price: float = Field(ge=0)


class DatabentoLimit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: float | None = None


class DatabentoNotebook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: str = Field(max_length=40)
    project: str = Field(max_length=80)
    editor: Literal["marimo", "jupyter"] = "marimo"


class DatabentoBook(BaseModel):
    project: str
    file: str


class DatabentoMarketAsk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str = Field(pattern=r"^[A-Z0-9]{2,12}\.[A-Z0-9]{2,16}$")


class DatabentoDates(BaseModel):
    schemas: list[str]
    first: date
    last: date


class Databento:
    def __init__(
        self,
        context: ApplicationContext,
        downloads: Queue,
        *,
        transport: httpx.BaseTransport | None = None,
        store: Callable[[], Store] | None = None,
        wait: float = _POLL,
    ) -> None:
        self.context = context
        self.downloads = downloads
        self.transport = transport
        self.wait = wait
        self.store = store or downloads.store
        self.orders = databento.Orders(context.paths.data_root, downloads.folder, self.store)
        self.quotes: dict[str, tuple[databento.Choice, float]] = {}
        self.running: dict[str, threading.Thread] = {}
        self.stopping: set[str] = set()
        self._lock = threading.Lock()

    def client(self) -> databento.Client:
        key = self.downloads.keys.get("databento")
        if not key:
            raise FinThesisError("Connect Databento first.")
        return databento.Client(key, self.transport)

    def state(self) -> DatabentoState:
        return DatabentoState(
            connected=bool(self.downloads.keys.get("databento")),
            limit=self.orders.limit(),
            orders=[self._order(o) for o in reversed(self.orders.all())],
        )

    def _order(self, order: databento.Order) -> DatabentoOrder:
        symbol, _ = order.choice.symbols()
        market = databento.MARKET_NAMES.get(order.choice.dataset, order.choice.dataset)
        return DatabentoOrder(
            id=order.id,
            market=market,
            what=f"{symbol}, {databento.SCHEMAS[order.choice.data]}",
            first=order.choice.first,
            last=order.choice.last,
            price=order.price,
            state=order.state,
            message=order.message,
            until=order.until,
            running=order.id in self.running,
        )

    def quote(self, choice: databento.Choice) -> DatabentoQuote:
        """Everything here is free."""
        if choice.data not in databento.SCHEMAS:
            raise FinThesisError("Databento is not asked for this kind of data.")
        if choice.last < choice.first:
            raise FinThesisError("The last day is before the first.")
        runs = self.orders.missing(choice)
        if not runs:
            return DatabentoQuote(
                id="", price=0, first=choice.first, last=choice.last, later=0, bytes=0,
                free=0, problems=[], notes=["You already have all of these days."],
                limit=self.orders.limit(),
            )  # fmt: skip
        first, last = runs[0]
        wanted = choice.model_copy(update={"first": first, "last": last})
        schema = databento.SCHEMAS[choice.data]
        with self.client() as client:
            start, end = client.span(choice.dataset, schema)
            if first < start or last >= end:
                raise FinThesisError(
                    f"Databento has this from {start:%-d %b %Y} to "
                    f"{end - timedelta(days=1):%-d %b %Y}. Choose days within that."
                )
            partly = client.resolve(wanted, first, last + timedelta(days=1))
            problems = client.conditions(choice.dataset, first, last)
            price = client.cost(wanted, first, last)
            size = client.size(wanted, first, last)
        notes: list[str] = []
        if partly:
            notes.append("Databento knows this name on only some of these days.")
        if choice.form == "front":
            notes.append(
                "A front contract changes to the next one over time, and the price jumps then."
            )
        identity = uuid.uuid4().hex
        with self._lock:
            while len(self.quotes) >= 50:
                del self.quotes[next(iter(self.quotes))]
            self.quotes[identity] = (wanted, price)
        self.orders.folder.mkdir(parents=True, exist_ok=True)
        return DatabentoQuote(
            id=identity,
            price=round(price, 2),
            first=first,
            last=last,
            later=len(runs) - 1,
            bytes=size,
            free=shutil.disk_usage(self.orders.folder).free,
            problems=[
                f"{day:%-d %b %Y}: {'not ready' if said == 'pending' else said}"
                for day, said in problems
            ],
            notes=notes,
            limit=self.orders.limit(),
        )

    def buy(self, body: DatabentoBuy) -> DatabentoOrder:
        with self._lock:
            found = self.quotes.get(body.quote)
        if not found:
            raise FinThesisError("See the price again before buying. Nothing was bought.")
        choice, price = found
        # The button cannot say more was accepted than was quoted.
        with self.client() as client:
            order = self.orders.buy(client, choice, min(body.price, round(price, 2)))
        if order.state == "ordered":
            self.resume(order.id)
        return self._order(order)

    def resume(self, identity: str) -> None:
        """Waits for an order and downloads it. Free."""
        self.orders.find(identity)
        with self._lock:
            self.stopping.discard(identity)
            if identity in self.running:
                return
            thread = threading.Thread(target=self._work, args=(identity,), daemon=True)
            self.running[identity] = thread
            thread.start()

    def _work(self, identity: str) -> None:
        stopped = lambda: identity in self.stopping  # noqa: E731
        try:
            while not stopped():
                # Read each time, so that a removed key stops it.
                with self.client() as client:
                    order = self.orders.advance(client, identity, stopped)
                if order.state != "ordered":
                    break
                for _ in range(int(self.wait / 0.1) or 1):
                    if stopped():
                        break
                    threading.Event().wait(min(0.1, self.wait))
        except databento.engine.Stopped:
            pass
        except (FinThesisError, OSError) as error:
            self.orders.change(identity, message=str(error))
        finally:
            if identity in self.stopping:
                self.orders.change(
                    identity,
                    message="Stopped. This order is already paid for: "
                    "Continue downloads it free while Databento keeps the files.",
                )
            with self._lock:
                self.running.pop(identity, None)

    def stop(self, identity: str) -> None:
        with self._lock:
            if identity in self.running:
                self.stopping.add(identity)

    def join(self) -> None:
        for thread in list(self.running.values()):
            thread.join(timeout=30)

    def notebook(self, body: DatabentoNotebook) -> DatabentoBook:
        order = self.orders.find(body.order)
        if order.state != "done":
            raise FinThesisError("This data is not here yet.")
        paths = self.context.paths
        project = projects.resolve(paths, body.project)
        choice = order.choice
        source = notebook.Source(
            choice.target(),
            self.store().folder("raw", self.orders.name_of(choice)),
            choice.first,
            choice.last,
            choice.data,
        )
        content = notebook.content(body.editor, [source])
        ignore_saved(paths, project)
        base = f"databento-{choice.name.lower().replace(' ', '-')}-{choice.data}"
        suffix = ".py" if body.editor == "marimo" else ".ipynb"
        file = publish_notebook(paths, project, base, suffix, content)
        return DatabentoBook(project=project.id, file=file)


def _refuse(error: Exception) -> HTTPException:
    return HTTPException(409, str(error))


_ERRORS = (FinThesisError, OSError)


def router(account: Databento) -> APIRouter:
    api = APIRouter(prefix="/databento")

    @api.get("")
    def state() -> DatabentoState:
        try:
            return account.state()
        except _ERRORS as error:
            raise _refuse(error) from None

    @api.post("/markets")
    async def markets() -> DatabentoMarkets:
        def ask() -> list[str]:
            with account.client() as client:
                return client.datasets()

        try:
            codes = await asyncio.to_thread(ask)
        except _ERRORS as error:
            raise _refuse(error) from None
        found = [DatabentoMarket(code=c, name=databento.MARKET_NAMES.get(c, c)) for c in codes]
        order = list(databento.MARKET_NAMES)
        found.sort(key=lambda m: (order.index(m.code) if m.code in order else len(order), m.code))
        return DatabentoMarkets(markets=found)

    @api.post("/market")
    async def market(body: DatabentoMarketAsk) -> DatabentoDates:
        def ask() -> DatabentoDates:
            with account.client() as client:
                schemas = client.schemas(body.dataset)
                first, end = client.span(body.dataset)
            return DatabentoDates(schemas=schemas, first=first, last=end - timedelta(days=1))

        try:
            return await asyncio.to_thread(ask)
        except _ERRORS as error:
            raise _refuse(error) from None

    @api.post("/quote")
    async def quote(body: databento.Choice) -> DatabentoQuote:
        if body.last > datetime.now(UTC).date():
            raise _refuse(FinThesisError("Choose days that are over."))
        try:
            return await asyncio.to_thread(account.quote, body)
        except _ERRORS as error:
            raise _refuse(error) from None

    @api.post("/buy")
    async def buy(body: DatabentoBuy) -> DatabentoOrder:
        try:
            return await asyncio.to_thread(account.buy, body)
        except _ERRORS as error:
            raise _refuse(error) from None

    def act(do: Callable[[], None]) -> DatabentoState:
        try:
            do()
            return account.state()
        except _ERRORS as error:
            raise _refuse(error) from None

    @api.post("/orders/{identity}/continue")
    def resume(identity: str) -> DatabentoState:
        def do() -> None:
            account.client().__exit__()
            account.resume(identity)

        return act(do)

    @api.post("/orders/{identity}/stop")
    def stop(identity: str) -> DatabentoState:
        return act(lambda: account.stop(identity))

    @api.post("/orders/{identity}/dismiss")
    def dismiss(identity: str) -> DatabentoState:
        return act(lambda: account.orders.dismiss(identity))

    @api.post("/limit")
    def limit(body: DatabentoLimit) -> DatabentoState:
        return act(lambda: account.orders.set_limit(body.limit))

    @api.post("/notebook")
    def make(body: DatabentoNotebook) -> DatabentoBook:
        try:
            return account.notebook(body)
        except _ERRORS as error:
            raise _refuse(error) from None

    return api
