"""The panel that every Get button opens: what, when, and how much it is.

Choosing asks nobody: it reads the Instruments list and the registry. The sources are
asked for the size only by ``check``, a few at a time. What was checked is then ordered
from the same queue, in the same way, as on the Get data page.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.datastore import coverage
from forge.datastore.store import MANIFEST, Store
from forge.getdata import alpaca, catalogue, engine, inside, questions
from forge.getdata.catalogue import DataKind, KindSource
from forge.getdata.inside import Amounts, Inside
from forge.getdata.jobs import GetJob, GetKind, GetPart, Queue
from forge.getdata.standard import left as unmade
from forge.getdata.standard import within
from forge.getdata.targets import MORE_NAMES, NAMES, DataTarget, category
from forge.instruments import alpaca as brokerage
from forge.instruments import markets
from forge.instruments.browse import Saved
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import adapters, holdings
from forge.studio.get_data import label_of, pair_id, parts_of, stock, target_of_row
from forge.studio.holdings import Holding, Index, Known
from forge.studio.my_dataset import target_of
from forge.studio.my_rows import MyDays, Reader, free_space, market_of

MOST = 20
# How many sources are asked at the same time, and how long one line may take.
_AT_ONCE = 4
_PATIENCE = 90.0
_KEPT = 12
# How far back the newest day is looked for: some sources publish whole months.
_SEARCHED = 62
type Interval = Literal["1m", "5m", "15m", "1h", "4h", "1d"]


class OrderItem(BaseModel):
    """An instrument as the list names it, or a dataset of My data."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    # A crypto exchange, or "stocks" or "etfs".
    exchange: str = Field(default="", max_length=64)
    section: str = Field(default="", max_length=64)
    symbol: str = Field(default="", max_length=100)
    # The name of an original, when it is asked for from My data.
    dataset: str = Field(default="", max_length=220)


class OrderAsk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[OrderItem] = Field(min_length=1, max_length=200)
    kinds: list[GetKind] = Field(default_factory=list[GetKind], max_length=20)
    first: date
    last: date
    # The newest complete day there is up to ``last``, instead of the dates.
    one_day: bool = False
    interval: Interval = "1m"
    # Only these days, such as the missing ones.
    days: list[MyDays] = Field(default_factory=list[MyDays], max_length=2000)
    # The Standard format too, for what can be converted.
    standard: bool = False


class OrderKind(BaseModel):
    id: GetKind
    name: str
    tag: str
    about: str
    # The sizes of a bar there are; empty when the kind has none.
    intervals: list[str]


class OrderLine(BaseModel):
    """One kind of data of one instrument."""

    item: int
    label: str
    kind: GetKind
    name: str
    source: str
    source_name: str
    # none: the source has no such data. key: the person's own key is needed first.
    state: Literal["get", "here", "none", "key"]
    why: str = ""
    wanted: int = 0
    here: int = 0
    # What to know about this source's dates.
    note: str = ""
    # Filled in by the check. nothing: the source has no files for these days.
    size: Literal["", "asking", "known", "unknown", "nothing"] = ""
    bytes: int | None = None
    exact: bool = True
    # How many files that is, when the source has files.
    files: int | None = None
    # The days there are afterwards, and the newest of them.
    days: int | None = None
    newest: date | None = None
    said: str = ""
    # Whether the Standard format can be made of this, or why not now.
    standard: Literal["", "ready", "missing", "old"] = ""
    # What only the original has.
    only: str = ""
    # The days that are here without it, and about how much room it needs.
    unmade: int = 0
    standard_bytes: int = 0


class OrderInside(BaseModel):
    """What the files of one kind from one source are, for all lines that share it."""

    kind: GetKind
    name: str
    source_name: str
    about: Inside
    amounts: Amounts


class OrderChosen(BaseModel):
    label: str
    source_name: str


class OrderPlan(BaseModel):
    items: list[OrderChosen]
    # Those that no source here has anything of.
    without: list[str]
    kinds: list[OrderKind]
    lines: list[OrderLine]
    inside: list[OrderInside]
    # What is wrong with the dates, or "".
    problem: str
    days: int
    # Yesterday in UTC: the last day anyone can have.
    last: date
    free: int
    # What stays free, and what is asked about first.
    reserve: int
    big: int
    # The Get data page with the same things chosen.
    more: str


class OrderCheck(BaseModel):
    id: str
    state: Literal["running", "done", "stopped"] = "running"
    lines: list[OrderLine]
    inside: list[OrderInside] = []
    bytes: int = 0
    # About how much more the Standard format needs, when it was asked for.
    standard_bytes: int = 0
    exact: bool = True
    unknown: int = 0
    fits: bool = True
    free: int = 0


class OrderStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=64)
    then: Literal["notebook", "download"] = "download"
    project: str | None = None
    editor: Literal["marimo", "jupyter"] = "marimo"
    compare: bool = False
    question: str = Field(default="", max_length=40)


class OrderNotebook(OrderAsk):
    project: str
    editor: Literal["marimo", "jupyter"] = "marimo"
    compare: bool = False
    question: str = Field(default="", max_length=40)


class OrderOpened(BaseModel):
    project: str
    notebook: str


class ItemKind(BaseModel):
    """One kind of data an instrument has, on its details."""

    id: GetKind
    name: str
    tag: str
    source_name: str
    price: str
    note: str
    # The page that offers it, for a source with its own list, price or rules.
    path: str = ""
    # Whether that source surely has this instrument, or its page has to be looked at.
    sure: bool = True


class QuestionNeed(BaseModel):
    kind: GetKind
    name: str
    # Of the days that would be good to have.
    days: int
    here: int


class ItemQuestion(BaseModel):
    """A question to start from, and what it needs that is here already."""

    id: str
    ask: str
    about: str
    needs: list[QuestionNeed]
    interval: Interval
    first: date
    last: date
    # some: not every day is here, and still enough of them to begin.
    state: Literal["ready", "some", "get"]


class ItemData(BaseModel):
    label: str
    kinds: list[ItemKind]
    here: list[Holding]
    questions: list[ItemQuestion] = Field(default_factory=list[ItemQuestion])


@dataclass
class _Chosen:
    label: str
    pair: str
    target: DataTarget
    known: Known


@dataclass
class _Work:
    ask: OrderAsk
    check: OrderCheck
    chosen: list[_Chosen]
    stopped: bool = False
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[None] | None = None
    thread: threading.Thread | None = field(default=None, repr=False)


def _source(kind: DataKind, target: DataTarget) -> KindSource | None:
    """The source's own files of this kind, for this type of instrument."""
    # Option trades come for a whole coin, so only an option asks for them.
    if (kind.id == "option-trades") != (target.type == "option"):
        return None
    for source in kind.sources:
        if source.id == target.source and not source.page and not source.adapter:
            return source if getattr(source, target.type) else None
    return None


def _note(source: KindSource, target: DataTarget) -> str:
    if source.months:
        return "Whole months only, published after the month ends."
    if source.late and target.type != "spot":
        return f"Published about {source.late} days late."
    since = str(getattr(source, target.type))
    return f"{since}." if since.endswith("only") else ""


def _inside(ask: OrderAsk, chosen: list[_Chosen], lines: list[OrderLine]) -> list[OrderInside]:
    """What the files are, and after the check how much is in those still to be fetched."""
    groups: dict[inside.Asked, list[OrderLine]] = {}
    for line in lines:
        if line.state == "none" or line.size == "nothing":
            continue
        target = chosen[line.item].target
        (first, *_) = parts_of(target.source, [target], [line.kind], ask.interval)
        one = inside.asked(first.target, first.data)._replace(base="", quote="")
        groups.setdefault(one, []).append(line)
    found: list[OrderInside] = []
    for one, some in groups.items():
        targets = [chosen[line.item].target for line in some]
        bases, quotes = {t.base or "" for t in targets}, {t.quote or "" for t in targets}
        one = one._replace(
            base=bases.pop() if len(bases) == 1 else "",
            quote=quotes.pop() if len(quotes) == 1 else "",
        )
        # A sum with an unknown part would be too small, so then nothing is said.
        new = [line for line in some if line.state == "get"]
        known = bool(new) and all(line.size == "known" and line.files for line in new)
        about = inside.describe(one)
        amounts = inside.amounts(
            one,
            sum(line.files or 0 for line in new) if known else None,
            sum(line.bytes or 0 for line in new) if known else None,
            sets=len(new) or 1,
        )
        if about and amounts:
            head = some[0]
            found.append(
                OrderInside(
                    kind=head.kind,
                    name=head.name,
                    source_name=head.source_name,
                    about=about,
                    amounts=amounts,
                )
            )
    return found


class Orders:
    def __init__(self, context: ApplicationContext, downloads: Queue) -> None:
        self.context = context
        self.downloads = downloads
        self.root = context.paths.data_root
        self.saved = Saved(self.root)
        self.shares = markets.Saved(self.root)
        self.reader = Reader(self.store)
        self._works: dict[str, _Work] = {}
        self._lock = threading.RLock()

    def store(self) -> Store:
        return Store(self.context.paths, testing=self.context.testing)

    def index(self) -> Index:
        return Index.of(self.reader)

    def yesterday(self) -> date:
        today = cast("date | None", self.downloads.options.get("today"))
        return (today or datetime.now(UTC).date()) - timedelta(days=1)

    # What was chosen

    def _choose(self, item: OrderItem) -> _Chosen | OrderItem:
        """What a source calls the instrument, or the item itself when none has it."""
        if item.dataset:
            dataset = self.reader.held("raw", item.dataset).dataset
            if not (asked := target_of(dataset)):
                raise FinThesisError("More days of this data come from the page of its source.")
            target = asked[0]
            pair = f"stock|{target.symbol}"
            if target.type != "stock":
                parts = [target.base, target.quote or "", target.type, target.settle or "", ""]
                # An expiry is not in the dataset, so a dated future is searched by hand.
                known = target.base and target.type in ("spot", "perpetual")
                pair = "|".join(str(part) for part in parts) if known else ""
            label = f"{market_of(dataset)}, {NAMES[target.source]}"
            return _Chosen(label, pair, target, holdings.known_target(target))
        if item.exchange in ("stocks", "etfs"):
            found = self.shares.snapshot(item.exchange).listings_of(item.symbol)
            row = next((r for r in found.iter_rows(named=True) if r["symbol"] == item.symbol), None)
            if row is None:
                raise FinThesisError(f"{item.symbol} is no longer in the list.")
            symbol = brokerage.symbol_of(item.symbol)
            theirs = brokerage.assets(self.root)
            if row["listed_in_country"] != holdings.US or (theirs and symbol not in theirs):
                return item
            try:
                target = stock(symbol)
            except ValidationError:
                return item
            label = f"{row['name']}, Alpaca"
            return _Chosen(label, f"stock|{symbol}", target, holdings.known_target(target))
        snapshot = self.saved.snapshot()
        row = snapshot.find(item.exchange, item.section, item.symbol)
        if row is None:
            raise FinThesisError(f"{item.symbol} is no longer in the list.")
        target = target_of_row(row)
        if target is None:
            return item
        label = f"{label_of(row) if row['base'] else item.symbol}, {NAMES[target.source]}"
        if target.type == "option":
            label = f"{target.base} options, {NAMES[target.source]}"
        return _Chosen(label, pair_id(row), target, holdings.known_target(target))

    def _every(self, items: list[OrderItem]) -> list[_Chosen | OrderItem]:
        every = list(dict.fromkeys(items))
        if len(every) > MOST:
            raise FinThesisError(f"Choose at most {MOST} instruments at once.")
        return [self._choose(item) for item in every]

    def chosen(self, items: list[OrderItem]) -> list[_Chosen]:
        return [one for one in self._every(items) if isinstance(one, _Chosen)]

    # The plan. Nobody is asked.

    def _dates(self, ask: OrderAsk) -> tuple[str, list[date]]:
        """What is wrong with the dates, and every day that is asked for."""
        end = self.yesterday()
        if ask.one_day:
            return "", [min(ask.last, end)]
        if ask.last < ask.first:
            return "The first day must come before the last.", []
        if ask.first > end:
            return "Choose days that are already over.", []
        only = [(run.first, run.last) for run in ask.days] or None
        if (min(ask.last, end) - ask.first).days > 366 * 30:
            return "Choose at most 30 years.", []
        return "", engine.days_between(ask.first, min(ask.last, end), only)

    def _here(self, part: GetPart, wanted: list[date]) -> set[date]:
        """The wanted days that are here whole, counted as the downloader counts them."""
        if not wanted:
            return set()
        spans = [
            (int(str(f["start_time"])), int(str(f["end_time"])))
            for f in engine.held_files(self.store(), part.target.dataset(part.data))
            if f.get("start_time") is not None and f.get("end_time") is not None
        ]
        return set(wanted) & set(engine.covered(spans, wanted[0], wanted[-1]))

    def _line(
        self, ask: OrderAsk, number: int, one: _Chosen, kind: DataKind, wanted: list[date]
    ) -> OrderLine:
        target = one.target
        line = OrderLine(
            item=number,
            label=one.label,
            kind=cast("GetKind", kind.id),
            name=kind.name,
            source=target.source,
            source_name=NAMES[target.source],
            state="none",
            wanted=len(wanted),
        )
        source = _source(kind, target)
        if source is None:
            line.why = "Not available for this one"
            return line
        if source.intervals and ask.interval not in source.intervals:
            line.why = f"Only {', '.join(source.intervals)} here"
            return line
        line.note = _note(source, target)
        parts = parts_of(target.source, [target], [line.kind], ask.interval)
        days = set(wanted)
        for part in parts:
            days &= self._here(part, wanted)
        line.here = len(days)
        if wanted and len(days) == len(wanted):
            line.state = "here"
        elif target.source == "alpaca" and self.downloads.alpaca_key() is None:
            line.state, line.why = "key", "Needs your own free Alpaca key"
        else:
            line.state = "get"
        self._standard(line, target, parts, wanted)
        return line

    def _standard(
        self, line: OrderLine, target: DataTarget, parts: list[GetPart], wanted: list[date]
    ) -> None:
        """Whether this can be had in the Standard format, and what is here without it."""
        maker = self.downloads.standard
        if not maker or len(parts) != 1:
            return
        data, name = parts[0].data, target.dataset(parts[0].data)
        offer = maker.offers(target.source, target.category, data)
        if not offer:
            line.standard = maker.needed(target.source, data) or ""
            return
        line.standard, line.only = "ready", offer.only
        store = self.store()
        if not wanted or not (store.folder("raw", name) / MANIFEST).is_file():
            return
        runs = coverage.merged((day.toordinal(), day.toordinal()) for day in wanted)
        left = within(unmade(store.load(name, "raw"), maker.made(name)), runs)
        touched = [days for file in left if (days := coverage.touched(file))]
        line.unmade = len(
            {day for a, b in touched for day in range(a, b + 1)} & {d.toordinal() for d in wanted}
        )
        line.standard_bytes = round(sum(file.bytes for file in left) * offer.size)

    def _lines(self, ask: OrderAsk, chosen: list[_Chosen], wanted: list[date]) -> list[OrderLine]:
        kinds = [kind for kind in catalogue.load().kinds if kind.id in ask.kinds]
        return [
            self._line(ask, number, one, kind, wanted)
            for number, one in enumerate(chosen)
            for kind in kinds
        ]

    def plan(self, ask: OrderAsk) -> OrderPlan:
        every = self._every(ask.items)
        chosen = [one for one in every if isinstance(one, _Chosen)]
        problem, wanted = self._dates(ask)
        kinds: list[OrderKind] = []
        for kind in catalogue.load().kinds:
            sources = [source for one in chosen if (source := _source(kind, one.target))]
            if sources:
                offered = {step for source in sources for step in source.intervals}
                kinds.append(
                    OrderKind(
                        id=cast("GetKind", kind.id),
                        name=kind.name,
                        tag=kind.tag,
                        about=kind.about,
                        intervals=[step for step in brokerage.TIMEFRAMES if step in offered],
                    )
                )
        asked = [kind.id for kind in kinds if kind.id in ask.kinds]
        ask = ask.model_copy(update={"kinds": asked})
        more = {
            "kind": asked[0] if asked else "",
            "also": ",".join(asked[1:]),
            "i": ",".join(dict.fromkeys(one.pair for one in chosen if one.pair)),
            "from": str(ask.last if ask.one_day else ask.first),
            "to": str(ask.last),
            "every": ask.interval if ask.interval != "1m" else "",
        }
        return OrderPlan(
            items=[
                OrderChosen(label=one.label, source_name=NAMES[one.target.source]) for one in chosen
            ],
            without=[one.symbol for one in every if isinstance(one, OrderItem)],
            kinds=kinds,
            lines=(lines := self._lines(ask, chosen, wanted)),
            inside=_inside(ask, chosen, lines),
            problem=problem,
            days=len(wanted),
            last=self.yesterday(),
            free=free_space(self.root),
            reserve=engine.KEEP_FREE,
            big=engine.BIG,
            more="/get-data?" + urlencode({name: value for name, value in more.items() if value}),
        )

    # The size. Each source is asked here, after a click.

    def check(self, ask: OrderAsk) -> OrderCheck:
        chosen = self.chosen(ask.items)
        problem, wanted = self._dates(ask)
        if problem:
            raise FinThesisError(problem)
        lines = self._lines(ask, chosen, wanted)
        if not any(line.state in ("get", "here") for line in lines):
            raise FinThesisError("No source here has this.")
        for line in lines:
            if line.state == "here":
                line.size, line.bytes, line.days = "known", 0, line.here
        check = OrderCheck(id=uuid.uuid4().hex, lines=lines, free=free_space(self.root))
        work = _Work(ask, check, chosen)
        with self._lock:
            for old in list(self._works)[: max(0, len(self._works) + 1 - _KEPT)]:
                if self._works[old].check.state != "running":
                    del self._works[old]
            self._works[check.id] = work
        started = threading.Event()
        work.thread = threading.Thread(target=self._run, args=(work, started), daemon=True)
        work.thread.start()
        started.wait(timeout=5)
        return self.checked(check.id)

    def _work(self, identity: str) -> _Work:
        with self._lock:
            if work := self._works.get(identity):
                return work
        raise FinThesisError("Check the size again.")

    def checked(self, identity: str) -> OrderCheck:
        work = self._work(identity)
        with self._lock:
            return work.check.model_copy(deep=True)

    def stop(self, identity: str) -> OrderCheck:
        work = self._work(identity)
        work.stopped = True
        if work.loop and work.task and not work.loop.is_closed():
            work.loop.call_soon_threadsafe(work.task.cancel)
        if work.thread:
            work.thread.join(timeout=10)
        return self.checked(identity)

    def shutdown(self) -> None:
        for identity, work in list(self._works.items()):
            if work.check.state == "running":
                self.stop(identity)

    def _run(self, work: _Work, started: threading.Event) -> None:
        async def every() -> None:
            work.loop, work.task = asyncio.get_running_loop(), asyncio.current_task()
            started.set()
            at_once = asyncio.Semaphore(_AT_ONCE)
            # One source is asked one thing at a time, so a slow one holds up only itself.
            each: dict[str, asyncio.Lock] = {}
            await asyncio.gather(
                *(
                    self._ask(work, line, at_once, each.setdefault(line.source, asyncio.Lock()))
                    for line in work.check.lines
                    if line.state == "get"
                )
            )

        try:
            # A thread does not inherit which registry Studio was opened on.
            with database_environment(testing=self.context.testing):
                asyncio.run(every())
        except asyncio.CancelledError:
            work.stopped = True
        finally:
            started.set()
            with self._lock:
                self._sum(work)

    def _sum(self, work: _Work) -> None:
        check = work.check
        for line in check.lines:
            if line.state == "get" and line.size in ("", "asking"):
                line.size, line.said = "unknown", "Not asked"
        known = [line for line in check.lines if line.size == "known"]
        check.bytes = sum(line.bytes or 0 for line in known)
        for line in check.lines if work.ask.standard else []:
            if line.standard == "ready":
                line.standard_bytes += self._more(work.chosen[line.item].target, line)
                check.standard_bytes += line.standard_bytes
        check.exact = all(line.exact for line in known)
        check.inside = _inside(work.ask, work.chosen, check.lines)
        check.unknown = sum(line.size == "unknown" for line in check.lines)
        check.free = free_space(self.root)
        room = check.bytes + check.standard_bytes
        check.fits = not room or check.free - room >= engine.KEEP_FREE
        check.state = "stopped" if work.stopped else "done"

    def _more(self, target: DataTarget, line: OrderLine) -> int:
        maker = self.downloads.standard
        offer = maker and maker.offers(target.source, target.category, line.kind)
        return round((line.bytes or 0) * offer.size) if offer else 0

    async def _ask(
        self, work: _Work, line: OrderLine, at_once: asyncio.Semaphore, alone: asyncio.Lock
    ) -> None:
        async with alone, at_once:
            line.size = "asking"
            try:
                async with asyncio.timeout(_PATIENCE):
                    found = await self._look(work, line)
            except TimeoutError:
                line.size, line.said = "unknown", f"{line.source_name} did not answer in time"
                return
            except FinThesisError as error:
                line.size, line.said = "unknown", str(error)
                return
            except (httpx.HTTPError, OSError) as error:
                line.size = "unknown"
                line.said = f"{line.source_name} could not be asked: {engine.why(error)}"
                return
            except Exception as error:  # One odd answer must not stop the other lines.
                line.size = "unknown"
                line.said = f"{line.source_name} could not be asked ({type(error).__name__})"
                return
            with self._lock:
                line.days = len(found.days)
                line.newest = found.days[-1] if found.days else None
                line.bytes, line.exact = found.bytes, found.exact
                line.said = found.said or line.said
                line.files = found.files or None
                line.size = "known" if found.bytes is not None else "unknown"
                if not found.days and not found.files:
                    line.size, line.bytes = "nothing", 0
                    line.said = f"{line.source_name} has no files for these days"

    async def _look(self, work: _Work, line: OrderLine) -> engine.Newer:
        """What would be fetched for one line."""
        ask, target = work.ask, work.chosen[line.item].target
        queue = self.downloads
        settings = cast("HttpSettings | None", queue.options.get("settings"))
        only = [(run.first, run.last) for run in ask.days] or None
        last = min(ask.last, self.yesterday())
        first = last - timedelta(days=_SEARCHED) if ask.one_day else ask.first
        stopped: Callable[[], bool] = lambda: work.stopped  # noqa: E731
        if target.source == "alpaca":
            found_counts = await alpaca.counts(
                target,
                last - timedelta(days=6) if ask.one_day else first,
                last,
                key=queue.alpaca_key(),
                settings=settings,
                transport=queue.transport,
                stopped=stopped,
            )
            wanted = set(engine.days_between(first, last, only))
            days = sorted(day for day in found_counts if day in wanted)
            days = days[-1:] if ask.one_day else days
            return alpaca.newer(line.kind, {day: found_counts[day] for day in days})
        found: list[engine.Newer] = []
        for part in parts_of(target.source, [target], [line.kind], ask.interval):
            assert isinstance(part.target, DataTarget)
            found.append(
                await engine.look(
                    part.target,
                    part.data,
                    first,
                    last,
                    settings=settings,
                    transport=queue.transport,
                    stopped=stopped,
                    held=engine.held_files(self.store(), part.target.dataset(part.data)),
                    only=only,
                    one_day=ask.one_day,
                )
            )
        days = sorted(set(found[0].days).intersection(*(one.days for one in found[1:])))
        sizes = [one.bytes for one in found]
        return engine.Newer(
            days,
            None if None in sizes else sum(size or 0 for size in sizes),
            all(one.exact for one in found),
            sum(one.files for one in found),
        )

    # The order

    def _job(self, ask: OrderAsk, chosen: list[_Chosen], lines: list[OrderLine]) -> GetJob:
        """The same parts, in the same order, as the Get data page asks for."""
        parts: list[GetPart] = []
        for source in dict.fromkeys(one.target.source for one in chosen):
            wanted = {
                (line.item, line.kind)
                for line in lines
                if line.source == source
                and line.state in ("get", "here")
                and line.size != "nothing"
            }
            for kind in ask.kinds:
                targets = [one.target for n, one in enumerate(chosen) if (n, kind) in wanted]
                parts += parts_of(source, targets, [kind], ask.interval)
        if ask.standard:
            # What is here whole is only converted. Its source is not asked again.
            here = {
                part.target.dataset(part.data)
                for line in lines
                if line.state == "here"
                for part in parts_of(
                    line.source, [chosen[line.item].target], [line.kind], ask.interval
                )
            }
            for part in parts:
                if (name := part.target.dataset(part.data)) in here:
                    part.here, part.dataset = True, name
        if not parts:
            raise FinThesisError("The sources have nothing for these days.")
        return GetJob(
            source=parts[0].target.source,
            parts=parts,
            first=ask.last - timedelta(days=_SEARCHED) if ask.one_day else ask.first,
            last=ask.last,
            only=[(run.first, run.last) for run in ask.days] or None,
            one_day=ask.one_day,
            standard=ask.standard,
        )

    def start(self, body: OrderStart) -> GetJob:
        work = self._work(body.id)
        check = work.check
        if check.state != "done":
            raise FinThesisError("Check the size first.")
        if body.then == "notebook" and not body.project:
            raise FinThesisError("Choose a project for the notebook.")
        job = self._job(work.ask, work.chosen, check.lines)
        room = check.bytes + check.standard_bytes
        if room and free_space(self.root) - room < engine.KEEP_FREE:
            raise FinThesisError("This does not fit on your disk.")
        job.then, job.project, job.editor = body.then, body.project, body.editor
        job.compare = body.compare and body.then == "notebook"
        if body.question and body.then == "notebook":
            job.question = questions.find(body.question).id
        # The size was seen. When a source did not say it, the queue still asks first.
        job.confirmed = not check.unknown
        return self.downloads.add(job)

    def notebook(self, body: OrderNotebook) -> OrderOpened:
        """A notebook of what is here already. Nobody is asked."""
        chosen = self.chosen(body.items)
        problem, wanted = self._dates(body)
        if problem:
            raise FinThesisError(problem)
        lines = self._lines(body, chosen, wanted)
        # A question says itself when its days are too few.
        some = bool(body.question)
        lines = [line for line in lines if line.state == "here" or (some and line.here)]
        if not lines:
            raise FinThesisError("This data is not here yet.")
        job = self._job(body, chosen, lines)
        job.then, job.project, job.editor = "notebook", body.project, body.editor
        job.compare = body.compare
        job.question = questions.find(body.question).id if body.question else ""
        for part in job.parts:
            part.state, part.dataset = "done", part.target.dataset(part.data or part.kind)
        if body.standard:
            made = {
                chosen[line.item].target.dataset(line.kind)
                for line in lines
                if line.standard == "ready" and line.here and not line.unmade
            }
            for part in job.parts:
                part.standard = part.dataset in made
        if not self.downloads.notebook or not (name := self.downloads.notebook(job)):
            raise FinThesisError("The notebook could not be made.")
        if self.downloads.used:
            for part in job.parts:
                self.downloads.used(job, part)
        return OrderOpened(project=body.project, notebook=name)

    # The details of one instrument

    def item(self, item: OrderItem) -> ItemData:
        chosen = self._choose(item)
        index = self.index()
        kinds: list[ItemKind] = []
        if isinstance(chosen, _Chosen):
            label, known = chosen.label, chosen.known
            for kind in catalogue.load().kinds:
                if source := _source(kind, chosen.target):
                    kinds.append(_offered(kind, source, _note(source, chosen.target)))
                if chosen.target.type == "stock":
                    kinds += _pages(kind, chosen.target.symbol)
        elif item.exchange in ("stocks", "etfs"):
            return ItemData(label=item.symbol, kinds=[], here=[])
        else:
            row = self.saved.snapshot().find(item.exchange, item.section, item.symbol)
            assert row
            label, known = str(row["name"] or item.symbol), holdings.known_row(row)
        if item.exchange not in ("stocks", "etfs", ""):
            row = self.saved.snapshot().find(item.exchange, item.section, item.symbol)
            assert row
            kinds += self._elsewhere(row, {kind.id for kind in kinds})
        return ItemData(
            label=label,
            kinds=kinds,
            here=holdings.holdings(index, known),
            questions=self._questions(item, chosen) if isinstance(chosen, _Chosen) else [],
        )

    def _questions(self, item: OrderItem, chosen: _Chosen) -> list[ItemQuestion]:
        """What can be asked of this instrument. Read from this computer alone."""
        first, last = questions.year(self.yesterday())
        found: list[ItemQuestion] = []
        kinds = {kind.id: kind for kind in catalogue.load().kinds}
        for one in questions.for_target(chosen.target):
            best: tuple[int, Interval, list[OrderLine]] | None = None
            for step in questions.STEPS:
                ask = OrderAsk(
                    items=[item], kinds=[*one.needs], first=first, last=last, interval=step
                )
                wanted = self._dates(ask)[1]
                lines = [self._line(ask, 0, chosen, kinds[need], wanted) for need in one.needs]
                if any(line.state == "none" for line in lines):
                    continue
                # The smallest bars that do, unless finer ones are here for more days.
                here = lines[one.needs.index("bars")].here
                if best is None or here > best[0]:
                    best = here, step, lines
            if best is None:
                continue
            _, step, lines = best
            ready = all(line.state == "here" for line in lines)
            enough = all(line.here >= one.least for line in lines)
            found.append(
                ItemQuestion(
                    id=one.id,
                    ask=one.ask,
                    about=one.about,
                    needs=[
                        QuestionNeed(kind=n.kind, name=n.name, days=n.wanted, here=n.here)
                        for n in lines
                    ],
                    interval=step,
                    first=first,
                    last=last,
                    state="ready" if ready else "some" if enough else "get",
                )
            )
        return found

    def _elsewhere(self, row: dict[str, object], have: set[GetKind]) -> list[ItemKind]:
        """What sources with a page of their own offer for it, with their own rules."""
        exchange, kind_of_market = str(row["exchange"]), str(row["type"])
        where = category(kind_of_market, str(row["section"]))
        found: list[ItemKind] = []
        ready = adapters.program(self.context) is not None
        for kind in catalogue.load().kinds:
            for source in kind.sources:
                if source.adapter and source.id == exchange and ready and kind.id not in have:
                    path = f"/data-sources/{source.id}/{source.adapter}"
                    note = "Through finthesis-adapters."
                    found.append(_offered(kind, source, note, path))
                if not source.page or getattr(source, kind_of_market, None) is None:
                    continue
                venue = holdings.recorded(exchange, where) if source.id == "cryptohftdata" else ""
                own = source.id == exchange and source.id in MORE_NAMES
                # Kraken's own page has spot alone; what a source does not have is not named.
                if not venue and not own:
                    continue
                query = {"data": kind.id, "venue": venue, "find": str(row["base"] or "")}
                values = urlencode({name: value for name, value in query.items() if value})
                path = f"/data-sources/{source.id}?{values}"
                found.append(_offered(kind, source, source.note, path, sure=False))
        return found


def _pages(kind: DataKind, symbol: str) -> list[ItemKind]:
    """Sources of US stocks with a page of their own, where their rules come first."""
    found: list[ItemKind] = []
    for source in kind.sources:
        if source.page and source.stock:
            query = urlencode({"data": kind.id, "find": symbol})
            path = f"/data-sources/{source.id}?{query}"
            found.append(_offered(kind, source, source.note, path, sure=False))
    return found


def _offered(
    kind: DataKind, source: KindSource, note: str, path: str = "", *, sure: bool = True
) -> ItemKind:
    return ItemKind(
        id=cast("GetKind", kind.id),
        name=kind.name,
        tag=kind.tag,
        source_name=source.name,
        price=source.price,
        note=note,
        path=path,
        sure=sure,
    )


def offers(row: dict[str, object]) -> Literal["order", "page", "none"]:
    """How data of a row of the crypto list can be had. Read from our own files."""
    target = target_of_row(row)
    if target and any(_source(kind, target) for kind in catalogue.load().kinds):
        return "order"
    exchange, kind_of_market = str(row["exchange"]), str(row["type"])
    where = category(kind_of_market, str(row["section"]))
    for kind in catalogue.load().kinds:
        for source in kind.sources:
            if source.page and getattr(source, kind_of_market, None) is not None:
                if source.id == exchange:
                    return "page"
                if source.id == "cryptohftdata" and holdings.recorded(exchange, where):
                    return "page"
    return "none"


def router(orders: Orders) -> APIRouter:
    api = APIRouter(prefix="/get-data/order")
    expected = (FinThesisError, OSError)

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(409, str(error))

    @api.post("")
    def plan(body: OrderAsk) -> OrderPlan:
        """What this would be. Asks no source."""
        try:
            return orders.plan(body)
        except expected as error:
            raise refuse(error) from None

    @api.post("/check")
    def check(body: OrderAsk) -> OrderCheck:
        try:
            return orders.check(body)
        except expected as error:
            raise refuse(error) from None

    @api.get("/check/{identity}")
    def checked(identity: str) -> OrderCheck:
        try:
            return orders.checked(identity)
        except expected as error:
            raise refuse(error) from None

    @api.post("/check/{identity}/stop")
    def stop(identity: str) -> OrderCheck:
        try:
            return orders.stop(identity)
        except expected as error:
            raise refuse(error) from None

    @api.post("/start")
    def start(body: OrderStart) -> GetJob:
        try:
            return orders.start(body)
        except expected as error:
            raise refuse(error) from None

    @api.post("/notebook")
    def notebook(body: OrderNotebook) -> OrderOpened:
        try:
            return orders.notebook(body)
        except (*expected, ValueError) as error:
            raise refuse(error) from None

    @api.get("/item")
    def item(exchange: str, symbol: str, section: str = "") -> ItemData:
        try:
            return orders.item(OrderItem(exchange=exchange, section=section, symbol=symbol))
        except expected as error:
            raise refuse(error) from None

    return api
