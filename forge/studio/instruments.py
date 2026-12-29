"""The Instruments page. Exchanges are contacted only by the refresh the user starts."""

import asyncio
import threading
from pathlib import Path
from typing import Annotated, Literal

import httpx
import polars as pl
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.instruments import details as words
from forge.instruments import store, through_ccxt
from forge.instruments.bookmarks import Key
from forge.instruments.browse import (
    LABELS,
    Filter,
    Saved,
    Snapshot,
    Wanted,
    leaves,
    plain,
    read_key,
)
from forge.instruments.follows import follows
from forge.instruments.model import EXCHANGES
from forge.instruments.refresh import ExchangeResult, names, refresh
from forge.instruments.values import obj
from forge.instruments.whats_new import Entry, Period, whats_new
from forge.lab.environments.management import all_managed
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import alpaca as account
from forge.studio import get_data, markets, mine, order

_PAGE = 100
_TYPE_NAMES = {
    "spot": "spot",
    "perpetual": "perpetual",
    "future": "future",
    "option": "option",
    "other": "instrument",
}


class InstrumentExchange(BaseModel):
    name: str
    label: str
    # Whether this exchange can be refreshed.
    available: bool
    count: int
    updated: str | None = None
    # What went wrong with its last refresh, by section.
    failed: list[str] = Field(default_factory=list[str])


class InstrumentRow(BaseModel):
    exchange: str
    name: str
    type: str
    coin: str | None
    # Empty for a group of options.
    section: str | None = None
    symbol: str | None = None
    status: str | None = None
    # The chosen columns.
    values: dict[str, str | None] = Field(default_factory=dict[str, str | None])
    # How many options a group holds.
    options: int | None = None
    # "a stock", when the exchange says the product follows one.
    follows: str | None = None
    # How data of it can be had: ordered here, from the page of a source, or not yet.
    data: Literal["order", "page", "none"] = "none"
    # The chosen columns as people read them, with their units.
    shown: dict[str, str] = Field(default_factory=dict[str, str])


class InstrumentUnits(BaseModel):
    """Amounts counted in different units: one has to be chosen to compare them."""

    key: str
    label: str
    units: list[str]


class InstrumentList(BaseModel):
    rows: list[InstrumentRow]
    total: int
    left_out: int
    page: int
    pages: int
    exchanges: list[InstrumentExchange]
    quotes: list[str]
    settles: list[str]
    needs_unit: list[InstrumentUnits] = Field(default_factory=list[InstrumentUnits])


class InstrumentOriginal(BaseModel):
    exchange: str
    label: str
    names: list[str]


class InstrumentWord(BaseModel):
    """One detail in plain words, or one of an exchange's own without any."""

    key: str
    label: str
    about: str
    topic: str
    kind: Literal["number", "date", "text"]
    show: str
    # The one exchange of a detail that has no explanation.
    exchange: str = ""
    coverage: str
    originals: list[InstrumentOriginal]
    example: str
    # Which units an amount is counted in here.
    units: list[str] = Field(default_factory=list[str])
    ccxt: bool = False


class InstrumentSet(BaseModel):
    name: str
    keys: list[str]


class InstrumentCatalogue(BaseModel):
    topics: list[str]
    sets: list[InstrumentSet]
    fields: list[InstrumentWord]


class InstrumentFieldWords(BaseModel):
    """One field of a record, in plain words where there are any."""

    name: str
    value: str
    label: str
    topic: str
    about: str
    text: str


class InstrumentField(BaseModel):
    key: str
    label: str
    exchange: str
    kind: Literal["number", "date", "text"]


class InstrumentRef(BaseModel):
    exchange: str
    section: str
    symbol: str
    label: str
    status: str | None = None


class InstrumentStrike(BaseModel):
    strike: str | None
    call: InstrumentRef | None = None
    put: InstrumentRef | None = None


class InstrumentExpiry(BaseModel):
    expires: str | None
    strikes: list[InstrumentStrike]


class InstrumentDetail(BaseModel):
    name: str
    value: str


class InstrumentChange(BaseModel):
    until: str
    label: str
    before: str
    after: str


class InstrumentDetails(BaseModel):
    exchange: str
    section: str
    symbol: str
    name: str
    about: str
    main: list[InstrumentDetail]
    everything: list[InstrumentDetail]
    changes: list[InstrumentChange]
    also: list[InstrumentRef]
    # "ccxt <version>" when the record came through CCXT.
    through: str | None = None
    # Get data with this instrument filled in, or "".
    get_data: str = ""
    # The main details as people read them, and every field with its words.
    main_text: list[InstrumentDetail] = Field(default_factory=list[InstrumentDetail])
    fields: list[InstrumentFieldWords] = Field(default_factory=list[InstrumentFieldWords])


class InstrumentHistory(BaseModel):
    exchange: str
    label: str
    since: str


class InstrumentNewsEntry(BaseModel):
    exchange: str
    label: str
    name: str
    type: str
    when: str
    status: str | None = None
    # Empty for a group of options.
    section: str | None = None
    symbol: str | None = None
    options: int | None = None


class InstrumentNewsChange(BaseModel):
    exchange: str
    label: str
    section: str
    symbol: str
    name: str
    when: str
    # The common column, or empty for one of the exchange's own fields.
    column: str
    detail: str
    before: str | None
    after: str | None


class InstrumentNews(BaseModel):
    history: list[InstrumentHistory]
    new: list[InstrumentNewsEntry]
    new_total: int
    gone: list[InstrumentNewsEntry]
    gone_total: int
    changed: list[InstrumentNewsChange]
    changed_total: int


class InstrumentCcxtEnvironment(BaseModel):
    id: str
    name: str
    # The version of CCXT installed there.
    version: str | None = None


class InstrumentCcxtExchange(BaseModel):
    name: str
    label: str
    popular: bool
    added: bool


class InstrumentCcxt(BaseModel):
    # The environment CCXT is read from, when one has it.
    environment: str | None = None
    version: str | None = None
    environments: list[InstrumentCcxtEnvironment]
    exchanges: list[InstrumentCcxtExchange]


class InstrumentRemove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exchange: str = Field(pattern=r"^[a-z0-9]+$", max_length=64)


class InstrumentRefresh(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exchanges: list[str] = Field(default_factory=list[str], max_length=200)


class InstrumentProgress(BaseModel):
    exchange: str
    label: str
    state: Literal["working", "done", "failed", "stopped"] = "working"
    message: str = ""


class InstrumentJob(BaseModel):
    running: bool = False
    exchanges: list[InstrumentProgress] = Field(default_factory=list[InstrumentProgress])


def _reasons(failed: dict[str, str]) -> list[str]:
    """Each reason once, after the sections it applies to."""
    sections: dict[str, list[str]] = {}
    for section, message in failed.items():
        sections.setdefault(message, []).append(section)
    return [f"{', '.join(names)}: {message}" for message, names in sections.items()]


def _label(data_root: Path, exchange: str) -> str:
    return EXCHANGES.get(exchange) or str(
        through_ccxt.POPULAR.get(exchange) or store.label(data_root, exchange)
    )


def _outcome(result: ExchangeResult, label: str) -> InstrumentProgress:
    failed = _reasons({s.section: s.message for s in result.sections if not s.ok})
    skipped = sum(s.skipped for s in result.sections)
    if result.message or failed:
        message = result.message or " ".join(failed)
        return InstrumentProgress(
            exchange=result.exchange,
            label=label,
            state="failed",
            message=message + " Any older list is still there.",
        )
    message = f"{sum(result.types.values()):,} instruments"
    if skipped:
        message += f", {skipped} unreadable and skipped"
    return InstrumentProgress(exchange=result.exchange, label=label, state="done", message=message)


class Refreshes:
    """One refresh at a time, on its own thread, so that the page stays usable."""

    def __init__(
        self, context: ApplicationContext, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.context = context
        self.transport = transport
        self.job = InstrumentJob()
        self._lock = threading.Lock()
        self._stop: tuple[asyncio.AbstractEventLoop, asyncio.Task[object]] | None = None
        self.thread: threading.Thread | None = None

    def start(self, chosen: list[str]) -> InstrumentJob:
        root = self.context.paths.data_root
        exchanges = names(chosen, root, self.context.paths)
        added = [name for name in exchanges if name not in EXCHANGES]
        with self._lock:
            if self.job.running:
                raise FinThesisError("A refresh is already running.")
            if added:
                store.choose(root, add=added)
            self.job = InstrumentJob(
                running=True,
                exchanges=[
                    InstrumentProgress(exchange=n, label=_label(root, n)) for n in exchanges
                ],
            )
            started = threading.Event()
            self.thread = threading.Thread(target=self._run, args=(exchanges, started), daemon=True)
            self.thread.start()
        started.wait(timeout=5)
        return self.job.model_copy(deep=True)

    def _finished(self, result: ExchangeResult) -> None:
        found = _outcome(result, _label(self.context.paths.data_root, result.exchange))
        with self._lock:
            self.job.exchanges = [
                found if item.exchange == found.exchange else item for item in self.job.exchanges
            ]

    def _run(self, exchanges: list[str], started: threading.Event) -> None:
        async def work() -> None:
            task = asyncio.current_task()
            assert task is not None
            self._stop = (asyncio.get_running_loop(), task)
            started.set()
            await refresh(
                self.context.paths.data_root,
                exchanges,
                settings=self.context.settings.http,
                transport=self.transport,
                done=self._finished,
                paths=self.context.paths,
            )

        ending, why = "stopped", "Stopped. The older list is still there."
        try:
            asyncio.run(work())
        except asyncio.CancelledError:
            pass
        except Exception as error:  # noqa: BLE001 -- the page must not stay "running" forever
            ending, why = "failed", f"The refresh failed: {error}"
        finally:
            started.set()
            with self._lock:
                self.job.running = False
                for item in self.job.exchanges:
                    if item.state == "working":
                        item.state, item.message = ending, why

    def stop(self) -> InstrumentJob:
        current = self._stop
        if current and self.job.running:
            loop, task = current
            if not loop.is_closed():
                loop.call_soon_threadsafe(task.cancel)
            if self.thread:
                self.thread.join(timeout=10)
        return self.job.model_copy(deep=True)


def _exchanges(snapshot: Snapshot) -> list[InstrumentExchange]:
    counts = dict(snapshot.rows.group_by("exchange").len().iter_rows())
    found: list[InstrumentExchange] = []
    for name, label in snapshot.exchanges.items():
        meta = store.read_meta(store.path_of(snapshot.data_root, name))
        failed = obj(meta.get("failed"))
        found.append(
            InstrumentExchange(
                name=name,
                label=label,
                available=True,
                count=counts.get(name, 0),
                updated=str(meta["updated"]) if meta.get("updated") else None,
                failed=_reasons({k: str(v) for k, v in failed.items()}),
            )
        )
    return found


def _wanted(
    search: str = "",
    exchange: str = "",
    type: str = "",
    coin: str = "",
    quote: str = "",
    settle: str = "",
    status: str = "open",
    f: Annotated[list[str] | None, Query()] = None,
    column: Annotated[list[str] | None, Query()] = None,
    sort: str = "name",
    descending: bool = False,
    only: frozenset[Key] | None = None,
) -> Wanted:
    filters: list[Filter] = []
    for item in f or []:
        key, _, rest = item.partition("~")
        op, _, value = rest.partition("~")
        if value:
            filters.append(Filter(key, op, value))
    return Wanted(
        search[:200], exchange, type, coin, quote, settle,
        # What someone chose themselves is shown also when it is no longer traded.
        "any" if only is not None and status == "open" else status,
        filters[:20], (column or [])[:30], sort, descending, only,
    )  # fmt: skip


def _reference(row: dict[str, object], labels: dict[str, str]) -> InstrumentRef:
    return InstrumentRef(
        exchange=str(row["exchange"]),
        section=str(row["section"]),
        symbol=str(row["symbol"]),
        label=labels[str(row["exchange"])],
        status=plain(row["status"]),
    )


def _text(snapshot: Snapshot, key: str, index: int, value: str | None) -> str:
    """One cell as people read it."""
    detail = read_key(key).detail
    if detail and detail.column == "exchange" and value:
        return snapshot.exchanges.get(value, value)
    unit = snapshot.units(key)[index] if detail and detail.show in ("amount", "money") else None
    return words.shown(detail, value, unit)


def _column_name(snapshot: Snapshot, key: str) -> str:
    found = read_key(key)
    if found.detail:
        return found.detail.name
    matches = words.catalogue().by_field.get((found.exchange, found.name))
    name = matches[0][1].name if matches else found.name
    return f"{name} ({snapshot.exchanges.get(found.exchange, found.exchange)})"


def _candidates(snapshot: Snapshot, selected: list[str]) -> list[int]:
    """Rows to take examples from: the selected instrument, then well-known ones."""
    rows = snapshot.rows
    found: list[int] = []
    if len(selected) == 3 and (row := snapshot.find(*selected)):
        found.append(int(str(row["row"])))
    bitcoin = rows.filter(
        (pl.col("coin") == "BTC") & ~pl.col("status").is_in(["expired", "delisted"])
    )
    order = bitcoin.sort(
        pl.col("type") != "perpetual", pl.col("quote") != "USDT", "type", "exchange", "symbol"
    )
    # One of each exchange and type first, so that examples come from different places.
    first = order.unique(["exchange", "type"], keep="first", maintain_order=True)
    found += first["row"].to_list()
    return found


def _example(snapshot: Snapshot, key: str, candidates: list[int]) -> str:
    values = snapshot.values(key)
    index = next((i for i in candidates if values[i] is not None), None)
    if index is None:
        present = values.is_not_null().arg_true()
        index = int(present[0]) if present.len() else None
    if index is None:
        return "—"
    return _text(snapshot, key, index, plain(values[index]))


def _catalogue(snapshot: Snapshot, selected: list[str]) -> InstrumentCatalogue:
    catalogue = words.catalogue()
    explained, unexplained = snapshot.present
    candidates = _candidates(snapshot, selected)
    here = len(set(snapshot.rows["exchange"]))
    fields: list[InstrumentWord] = []
    for detail in catalogue.details.values():
        exchanges = explained.get(detail.id)
        if not exchanges:
            continue
        if len(exchanges) == here > 1:
            coverage = "All exchanges"
        elif len(exchanges) == 1:
            coverage = f"Only {snapshot.exchanges[next(iter(exchanges))]}"
        else:
            coverage = (
                "Most exchanges" if len(exchanges) > here / 2 else f"{len(exchanges)} exchanges"
            )
        units = snapshot.units(detail.id).drop_nulls().unique().to_list()
        fields.append(
            InstrumentWord(
                key=detail.id,
                label=detail.name,
                about=detail.about,
                topic=detail.topic,
                kind=detail.kind,  # pyright: ignore[reportArgumentType]
                show=detail.show,
                coverage=coverage,
                originals=[
                    InstrumentOriginal(
                        exchange=name,
                        label=snapshot.exchanges[name],
                        names=[n.field for n in found],
                    )
                    for name, found in detail.fields.items()
                    if name in exchanges
                ],
                example=_example(snapshot, detail.id, candidates),
                units=sorted(units),
            )
        )
    for (exchange, name), numeric in sorted(unexplained.items()):
        label = snapshot.exchanges[exchange]
        records = snapshot.own(exchange)
        example = next((records[i][name] for i in candidates if name in records[i]), None)
        if example is None:
            example = next((r[name] for r in records if name in r), "—")
        fields.append(
            InstrumentWord(
                key=f"{exchange}:{name}",
                label=name,
                about=words.NOT_EXPLAINED,
                topic=words.TECHNICAL,
                kind="number" if numeric else "text",
                show="text",
                exchange=exchange,
                coverage=f"Only {label}",
                originals=[InstrumentOriginal(exchange=exchange, label=label, names=[name])],
                example=example[:80],
                ccxt=exchange not in EXCHANGES,
            )
        )
    return InstrumentCatalogue(
        topics=list(catalogue.topics),
        sets=[InstrumentSet(name=n, keys=list(ids)) for n, ids in catalogue.sets.items()],
        fields=fields,
    )


def _field_words(row: dict[str, object], name: str, value: str) -> InstrumentFieldWords:
    exchange = str(row["exchange"])
    detail = words.catalogue().of(exchange, str(row["section"]), name)
    if detail is None:
        return InstrumentFieldWords(
            name=name, value=value, label=name, topic=words.TECHNICAL,
            about=words.NOT_EXPLAINED, text=value,
        )  # fmt: skip
    common = words.raw_value(detail, exchange, name, value)
    return InstrumentFieldWords(
        name=name,
        value=value,
        label=detail.name,
        topic=detail.topic,
        about=detail.about,
        text=words.shown(detail, common, words.unit(detail, row, name)),
    )


def _about(label: str, row: dict[str, object]) -> str:
    """Such as "Bybit perpetual · Follows a stock"."""
    text = f"{label} {_TYPE_NAMES.get(str(row['type']), 'instrument')}"
    said = follows(str(row["exchange"]), leaves(str(row["everything"])))
    return f"{text} · Follows {said}" if said else text


def _ccxt(context: ApplicationContext) -> InstrumentCcxt:
    """What can be added, read from files. Nothing is started or contacted."""
    paths, root = context.paths, context.paths.data_root
    chosen = store.chosen(root)
    found = through_ccxt.installation(paths, chosen.environment)
    installed = {i.environment: i.version for i in through_ccxt.installations(paths)}
    try:
        managed = all_managed(paths)
    except (FinThesisError, OSError):
        managed = []
    names_ = through_ccxt.listing(paths, found.environment) if found else []
    # An added exchange stays removable, also without CCXT.
    names_ += [name for name in chosen.exchanges if name not in names_]
    exchanges: list[InstrumentCcxtExchange] = []
    for name in names_:
        saved = store.read_meta(store.path_of(root, name)).get("label")
        exchanges.append(
            InstrumentCcxtExchange(
                name=name,
                label=str(through_ccxt.POPULAR.get(name) or saved or name),
                popular=name in through_ccxt.POPULAR,
                added=name in chosen.exchanges,
            )
        )
    return InstrumentCcxt(
        environment=found.environment if found else None,
        version=found.version if found else None,
        environments=[
            InstrumentCcxtEnvironment(id=e.id, name=e.name, version=installed.get(e.id))
            for e in managed
        ],
        exchanges=exchanges,
    )


def router(
    context: ApplicationContext,
    refreshes: Refreshes,
    brokerage: account.Alpaca | None = None,
) -> APIRouter:
    api = APIRouter(prefix="/instruments")
    saved = Saved(context.paths.data_root)
    own = mine.Mine(context, saved)
    api.include_router(mine.router(own))
    api.include_router(markets.router(context, saved, own, brokerage or account.Alpaca(context)))

    def invalid(error: Exception) -> HTTPException:
        return HTTPException(422, f"That filter cannot be used. {error}")

    @api.get("")
    def listing(
        search: str = "",
        exchange: str = "",
        type: str = "",
        coin: str = "",
        quote: str = "",
        settle: str = "",
        status: str = "open",
        f: Annotated[list[str] | None, Query()] = None,
        column: Annotated[list[str] | None, Query()] = None,
        sort: str = "name",
        descending: bool = False,
        page: Annotated[int, Query(ge=1)] = 1,
        view: mine.Only = "",
    ) -> InstrumentList:
        wanted = _wanted(
            search, exchange, type, coin, quote, settle, status, f, column, sort, descending,
            own.only(view),
        )  # fmt: skip
        snapshot = saved.snapshot()
        try:
            found = snapshot.listing(wanted)
            columns = {key: snapshot.values(key) for key in wanted.columns}
        except (ValueError, KeyError) as error:
            raise invalid(error) from None
        ordered = found.rows
        pages = max(1, -(-ordered.height // _PAGE))
        page = min(page, pages)
        rows: list[InstrumentRow] = []
        for item in ordered.slice((page - 1) * _PAGE, _PAGE).iter_rows(named=True):
            if item["row"] is None:
                rows.append(
                    InstrumentRow(
                        exchange=item["exchange"],
                        coin=item["coin"],
                        name=item["name"],
                        type="option",
                        options=item["options"],
                    )
                )
                continue
            row = snapshot.rows.row(item["row"], named=True)
            rows.append(
                InstrumentRow(
                    exchange=row["exchange"],
                    section=row["section"],
                    symbol=row["symbol"],
                    coin=row["coin"],
                    name=row["name"] or row["symbol"],
                    type=row["type"],
                    status=row["status"],
                    data=order.offers(row),
                    values={k: plain(v[item["row"]]) for k, v in columns.items()},
                    shown={
                        k: _text(snapshot, k, item["row"], plain(v[item["row"]]))
                        for k, v in columns.items()
                    },
                    follows=None
                    if item["options"]
                    else follows(
                        item["exchange"], leaves(snapshot.rows["everything"][item["row"]])
                    ),
                )
            )
        return InstrumentList(
            rows=rows,
            total=found.total,
            left_out=found.left_out,
            page=page,
            pages=pages,
            exchanges=_exchanges(snapshot),
            quotes=sorted(snapshot.rows["quote"].drop_nulls().unique()),
            settles=sorted(snapshot.rows["settle"].drop_nulls().unique()),
            needs_unit=[
                InstrumentUnits(key=key, label=_column_name(snapshot, key), units=units)
                for key, units in found.needs.items()
            ],
        )

    @api.get("/new")
    def news(
        period: Period = "7",
        search: str = "",
        exchange: str = "",
        type: str = "",
        coin: str = "",
        quote: str = "",
        settle: str = "",
        status: str = "open",
        f: Annotated[list[str] | None, Query()] = None,
    ) -> InstrumentNews:
        wanted = _wanted(search, exchange, type, coin, quote, settle, status, f)
        snapshot = saved.snapshot()
        try:
            found = whats_new(snapshot, wanted, period)
        except (ValueError, KeyError) as error:
            raise invalid(error) from None
        labels = snapshot.exchanges

        def entry(item: Entry) -> InstrumentNewsEntry:
            return InstrumentNewsEntry(
                exchange=item.exchange,
                label=labels[item.exchange],
                name=item.name,
                type=item.type,
                when=item.when.isoformat(),
                status=item.status,
                section=item.section,
                symbol=item.symbol,
                options=item.options,
            )

        return InstrumentNews(
            history=[
                InstrumentHistory(exchange=name, label=labels[name], since=since.isoformat())
                for name, since in found.since.items()
            ],
            new=[entry(item) for item in found.new],
            new_total=found.new_total,
            gone=[entry(item) for item in found.gone],
            gone_total=found.gone_total,
            changed=[
                InstrumentNewsChange(
                    exchange=c.exchange,
                    label=labels[c.exchange],
                    section=c.section,
                    symbol=c.symbol,
                    name=c.name,
                    when=c.when.isoformat(),
                    column=c.column,
                    detail=c.label,
                    before=c.was,
                    after=c.now,
                )
                for c in found.changed
            ],
            changed_total=found.changed_total,
        )

    @api.get("/catalogue")
    def catalogue(show: Annotated[list[str] | None, Query()] = None) -> InstrumentCatalogue:
        return _catalogue(saved.snapshot(), show or [])

    @api.get("/preview")
    def preview(
        column: Annotated[list[str] | None, Query()] = None,
        show: Annotated[list[str] | None, Query()] = None,
    ) -> list[InstrumentRow]:
        """Three real rows, from different exchanges when there are several."""
        snapshot = saved.snapshot()
        candidates = _candidates(snapshot, show or [])
        seen: set[str] = set()
        picked: list[int] = []
        for index in candidates:
            name = str(snapshot.rows["exchange"][index])
            if name not in seen:
                seen.add(name)
                picked.append(index)
        picked = list(dict.fromkeys(picked + candidates))[:3]
        try:
            columns = {key: snapshot.values(key) for key in (column or [])[:30]}
        except (ValueError, KeyError) as error:
            raise invalid(error) from None
        rows: list[InstrumentRow] = []
        for index in picked:
            row = snapshot.rows.row(index, named=True)
            rows.append(
                InstrumentRow(
                    exchange=row["exchange"],
                    section=row["section"],
                    symbol=row["symbol"],
                    coin=row["coin"],
                    name=row["name"] or row["symbol"],
                    type=row["type"],
                    status=row["status"],
                    shown={
                        k: _text(snapshot, k, index, plain(v[index])) for k, v in columns.items()
                    },
                )
            )
        return rows

    @api.get("/coins")
    def coins(search: str = "") -> list[str]:
        found = saved.snapshot().rows["coin"].drop_nulls()
        if search:
            found = found.filter(found.str.to_lowercase().str.starts_with(search.lower()))
        counted = found.value_counts().sort(["count", "coin"], descending=[True, False])
        return counted["coin"].head(100).to_list()

    @api.get("/fields")
    def fields() -> list[InstrumentField]:
        return [
            InstrumentField(key=key, label=label, exchange=exchange, kind=kind)  # pyright: ignore[reportArgumentType]
            for key, label, exchange, kind in saved.snapshot().fields
        ]

    @api.get("/options")
    def options(
        exchange: str,
        coin: str,
        search: str = "",
        quote: str = "",
        settle: str = "",
        status: str = "open",
        f: Annotated[list[str] | None, Query()] = None,
        view: mine.Only = "",
    ) -> list[InstrumentExpiry]:
        wanted = _wanted(
            search, exchange, "option", coin, quote, settle, status, f, only=own.only(view)
        )
        try:
            found = saved.snapshot().select(wanted).rows
        except (ValueError, KeyError) as error:
            raise invalid(error) from None
        expiries: dict[str | None, dict[tuple[object, ...], InstrumentStrike]] = {}
        order = ["expires", "strike", "quote", "symbol"]
        for row in found.sort(order, nulls_last=True).iter_rows(named=True):
            strikes = expiries.setdefault(plain(row["expires"]), {})
            strike = strikes.setdefault(
                (row["strike"], row["quote"], row["settle"]),
                InstrumentStrike(strike=plain(row["strike"])),
            )
            reference = _reference(row, store.shown(context.paths.data_root))
            reference.label = str(row["symbol"])
            if row["option"] == "put":
                strike.put = reference
            else:
                strike.call = reference
        return [
            InstrumentExpiry(expires=expires, strikes=list(strikes.values()))
            for expires, strikes in expiries.items()
        ]

    @api.get("/details")
    def details(exchange: str, section: str, symbol: str) -> InstrumentDetails:
        snapshot = saved.snapshot()
        row = snapshot.find(exchange, section, symbol)
        if row is None:
            raise HTTPException(404, "This instrument is no longer in the saved list.")
        same = [(name, row[name]) for name in ("coin", "type") if row[name] is not None]
        if row["type"] == "option":
            same += [(n, row[n]) for n in ("expires", "strike", "option") if row[n] is not None]
        others = snapshot.rows.filter(snapshot.rows["exchange"] != exchange)
        for name, value in same:
            others = others.filter(others[name] == value)
        others = others.filter(~others["status"].is_in(["expired", "delisted"]).fill_null(False))
        also: list[InstrumentRef] = []
        for other in others.sort("exchange", "symbol").head(30).iter_rows(named=True):
            reference = _reference(other, snapshot.exchanges)
            reference.label = f"{reference.label} {reference.symbol}"
            also.append(reference)
        return InstrumentDetails(
            exchange=exchange,
            section=section,
            symbol=symbol,
            name=str(row["name"] or symbol),
            about=_about(snapshot.exchanges[exchange], row),
            main=[
                InstrumentDetail(name=key, value=text)
                for key in LABELS
                if (text := plain(row[key])) is not None
            ],
            everything=[
                InstrumentDetail(name=name, value=value)
                for name, value in leaves(str(row["everything"])).items()
            ],
            changes=[
                InstrumentChange(until=until, label=label, before=before, after=after)
                for until, label, before, after in snapshot.changes(
                    exchange, section, symbol, formatted=True
                )
            ],
            also=also,
            get_data=get_data.find_data(row),
            through=str(row["source"]) if str(row["source"]).startswith("ccxt ") else None,
            main_text=[
                InstrumentDetail(
                    name=key,
                    value=_text(snapshot, key, int(str(row["row"])), text),
                )
                for key in LABELS
                if (text := plain(row[key])) is not None
            ],
            fields=[
                _field_words(row, name, value)
                for name, value in leaves(str(row["everything"])).items()
            ],
        )

    @api.get("/ccxt")
    def more() -> InstrumentCcxt:
        return _ccxt(context)

    @api.post("/ccxt/remove")
    def remove(body: InstrumentRemove) -> InstrumentCcxt:
        """Hide an exchange and stop refreshing it. Its file stays."""
        if refreshes.job.running:
            raise HTTPException(409, "Wait for the refresh to finish, or stop it.")
        store.choose(context.paths.data_root, remove=[body.exchange])
        return _ccxt(context)

    @api.post("/refresh")
    def start(body: InstrumentRefresh) -> InstrumentJob:
        try:
            return refreshes.start(body.exchanges)
        except FinThesisError as error:
            raise HTTPException(409, str(error)) from None

    @api.get("/refresh")
    def progress() -> InstrumentJob:
        return refreshes.job.model_copy(deep=True)

    @api.post("/refresh/stop")
    def stop() -> InstrumentJob:
        return refreshes.stop()

    return api
