"""The Get data page: what can be had, the queue, and the notebook that opens it."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Sequence
from contextlib import ExitStack, suppress
from datetime import date, timedelta
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from forge.datastore.store import Store
from forge.getdata import catalogue, inside, notebook, openbb, questions, use
from forge.getdata.jobs import GetJob, GetKind, GetPart, Queue
from forge.getdata.targets import MORE_NAMES, NAMES, DataTarget, category
from forge.instruments import alpaca, markets, places
from forge.instruments.alpaca import Key
from forge.instruments.browse import Saved, Snapshot
from forge.lab import editors, projects
from forge.lab import environments as env
from forge.lab.projects import imported
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.shared.switched_off import is_off
from forge.startup.context import ApplicationContext
from forge.studio import adapters, more_sources
from forge.studio.standard_page import StandardTable
from forge.studio.standard_page import table as standard_table

_SOURCES = tuple(NAMES)
_FOUND = 20


class GetInstrument(BaseModel):
    """One coin and type, with each source's own name for it."""

    id: str
    label: str
    targets: dict[str, DataTarget]


class GetRequest(BaseModel):
    source: str
    targets: list[DataTarget] = Field(min_length=1, max_length=20)
    kinds: list[GetKind] = Field(min_length=1)
    first: date
    last: date
    one_day: bool = False
    then: Literal["notebook", "download"] = "download"
    project: str | None = None
    editor: Literal["marimo", "jupyter"] = "marimo"
    interval: Literal["1m", "5m", "15m", "1h", "4h", "1d"] = "1m"
    # Alpaca's prices: as traded, or adjusted for splits.
    adjustment: Literal["raw", "split"] = "raw"
    # The Standard format too, for what can be converted.
    standard: bool = False
    # Say the size first, also when it is small.
    ask: bool = False


class GetQueue(BaseModel):
    jobs: list[GetJob]


def _text(value: object) -> str | None:
    return (
        None if value is None else format(value, "f") if hasattr(value, "is_finite") else str(value)
    )


def _label(row: dict[str, object]) -> str:
    pair = str(row["base"]) + (f"/{row['quote']}" if row["quote"] else "")
    kind = str(row["type"])
    expires = row["expires"]
    dated = f" {expires:%-d %b %Y}" if kind == "future" and expires else ""
    settled = ""
    if kind != "spot" and row["settle"] not in (None, row["quote"]):
        settled = f", paid in {row['settle']}"
    return f"{pair} {kind}{dated}{settled}"


def target_of_row(row: dict[str, object]) -> DataTarget | None:
    """What a row of the Instruments list is called at its own exchange, if data can
    be had there."""
    source = str(row["exchange"])
    if source not in _SOURCES or row["type"] not in ("spot", "perpetual", "future", "option"):
        return None
    steps = ("base", "quote", "settle", "price_step", "size_step", "contract_size")
    try:
        return DataTarget.model_validate(
            {
                "source": source,
                "type": row["type"],
                "category": category(str(row["type"]), str(row["section"])),
                "symbol": row["symbol"],
                **{key: _text(row[key]) for key in steps},
            }
        )
    except ValidationError:
        return None


def pair_id(row: dict[str, object]) -> str:
    """How Get data names a coin and type in its address, whatever the exchange."""
    expires = row["expires"]
    return "|".join(
        [
            str(row["base"]),
            str(row["quote"] or ""),
            str(row["type"]),
            str(row["settle"] or ""),
            expires.strftime("%Y%m%d") if isinstance(expires, date) else "",
        ]
    )


def label_of(row: dict[str, object]) -> str:
    return _label(row)


def find_data(row: dict[str, object]) -> str:
    """Get data with this row of the Instruments list filled in, when it can be."""
    source, kind, base = row["exchange"], row["type"], row["base"]
    if (
        source not in _SOURCES
        or source == "alpaca"
        or not base
        or kind not in ("spot", "perpetual", "future", "option")
    ):
        return ""
    if kind == "option" and source != "okx":
        return ""
    wanted = "option-trades" if kind == "option" else "trades"
    return "/get-data?" + urlencode({"kind": wanted, "i": pair_id(row)})


def instruments(snapshot: Snapshot, search: str, chosen: list[str]) -> list[GetInstrument]:
    """Matching coins, the best known first. ``chosen`` ids are always returned."""
    import polars as pl

    rows = snapshot.rows
    if not rows.height:
        return []
    rows = rows.filter(
        pl.col("exchange").is_in(_SOURCES)
        & pl.col("type").is_in(["spot", "perpetual", "future", "option"])
        & pl.col("base").is_not_null()
    ).with_columns(
        pair=pl.concat_str(
            [
                pl.col("base"),
                pl.col("quote").fill_null(""),
                pl.col("type"),
                pl.col("settle").fill_null(""),
                pl.col("expires").dt.strftime("%Y%m%d").fill_null(""),
            ],
            separator="|",
        )
    )
    words = [word for word in re.split(r"[\s/]+", search.strip().lower()) if word]
    matched = rows.filter(pl.col("type") != "option")
    for word in words:
        matched = matched.filter(
            pl.concat_str(
                [pl.col("base"), pl.col("quote"), pl.col("type"), pl.col("symbol")],
                separator=" ",
                ignore_nulls=True,
            )
            .str.to_lowercase()
            .str.contains(word, literal=True)
        )
    first = words[0].upper() if words else ""
    ranked = (
        matched.group_by("pair")
        .agg(
            exact=(pl.col("base") == first).any(),
            sources=pl.col("exchange").n_unique(),
            usual=pl.col("quote").is_in(["USDT"]).any(),
            base=pl.col("base").first(),
        )
        .sort(
            ["exact", "sources", "usual", "base", "pair"],
            descending=[True, True, True, False, False],
        )
    )
    keys = list(dict.fromkeys([*chosen, *ranked["pair"].head(_FOUND if words else 0).to_list()]))
    found: dict[str, GetInstrument] = {}
    for row in (
        rows.filter(pl.col("pair").is_in(keys)).sort("status", "symbol").iter_rows(named=True)
    ):
        item = found.setdefault(
            row["pair"], GetInstrument(id=row["pair"], label=_label(row), targets={})
        )
        # "trading" sorts after "delisted" and "expired", so it wins.
        if target := target_of_row(row):
            item.targets[target.source] = target
    return [found[key] for key in keys if key in found]


def stocks(saved: markets.Saved, search: str, chosen: list[str]) -> list[GetInstrument]:
    """US stocks and ETFs from the saved lists, for Alpaca.

    With a key, only the symbols Alpaca has, and any of them can be typed.
    """
    import polars as pl

    theirs = alpaca.assets(saved.data_root)
    words = search.strip().lower().split()
    wanted = [one.removeprefix("stock|") for one in chosen if one.startswith("stock|")]
    found: dict[str, str] = {}
    typed = alpaca.symbol_of(search.strip().upper())
    if typed in theirs:
        found[typed] = f"{typed} stock or ETF"
    for market, word in (("stocks", "stock"), ("etfs", "ETF")):
        rows = saved.snapshot(market).rows
        if not rows.height:
            continue
        rows = rows.filter(
            (pl.col("listed_in_country") == "United States")
            & (pl.col("mic").is_null() | (pl.col("mic") != places.OVER_THE_COUNTER))
            & (pl.col("status") != "delisted")
        )
        matched = rows
        for part in words:
            matched = matched.filter(pl.col("haystack").str.contains(part, literal=True))
        if not words:
            matched = matched.clear()
        first = words[0].upper() if words else ""
        matched = matched.sort((pl.col("symbol") != first), "rank").head(_FOUND)
        for row in (
            *rows.filter(pl.col("symbol").is_in(wanted)).iter_rows(named=True),
            *matched.iter_rows(named=True),
        ):
            symbol = alpaca.symbol_of(row["symbol"])
            if not theirs or symbol in theirs:
                found[symbol] = f"{symbol} {word} · {row['name']}"
    # A chosen symbol that no list names, such as one typed.
    for symbol in map(alpaca.symbol_of, wanted):
        found.setdefault(symbol, f"{symbol} stock or ETF")
    ordered = dict.fromkeys([*map(alpaca.symbol_of, wanted), *found])
    return [
        GetInstrument(
            id=f"stock|{symbol}",
            label=found[symbol],
            targets={"alpaca": stock(symbol)},
        )
        for symbol in list(ordered)[: _FOUND + len(wanted)]
        if symbol in found and re.fullmatch(r"[A-Z0-9.-]{1,20}", symbol)
    ]


def stock(symbol: str) -> DataTarget:
    return DataTarget(
        source="alpaca", type="stock", category="stock", symbol=symbol, base=symbol, quote="USD"
    )


def _sets(kind: GetKind, interval: str) -> list[str]:
    if kind == "bars":
        return [f"bars-{interval}"]
    if kind == "mark-index":
        return [f"mark-{interval}", f"index-{interval}"]
    return [kind]


def parts_of(
    source_id: str,
    targets: Sequence[DataTarget],
    kinds: Sequence[GetKind],
    interval: str,
    *,
    split: str = "",
) -> list[GetPart]:
    """What one source is asked for: what it does not have is left out.

    Every order is made here, from this page and from the panel on others.
    """
    sources = {
        kind.id: source
        for kind in catalogue.load().kinds
        for source in kind.sources
        if source.id == source_id
    }
    parts: list[GetPart] = []
    for kind in kinds:
        source = sources.get(kind)
        if source is None or (source.intervals and interval not in source.intervals):
            continue
        for target in targets:
            if kind == "option-trades" and target.base:
                target = _options(target)
            if getattr(source, target.type) is None:
                continue
            for data in _sets(kind, interval):
                # Only bars have prices adjusted for splits.
                part = GetPart(
                    target=target, kind=kind, data=data + (split if kind == "bars" else "")
                )
                if part not in parts:
                    parts.append(part)
    return parts


def _options(chosen: DataTarget) -> DataTarget:
    """OKX gives option trades for a whole coin, priced in USD."""
    return DataTarget(
        source=chosen.source,
        type="option",
        category="option",
        symbol=f"{chosen.base}-USD",
        base=chosen.base,
        quote="USD",
    )


def publish_notebook(
    paths: ProjectPaths, project: projects.Project, base: str, suffix: str, content: str
) -> str:
    """Write a new notebook under a name that is free."""
    with WorkspaceOwnership(paths), ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=folder)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        for number in range(1, 100):
            name = f"{base}{'' if number == 1 else f'-{number}'}{suffix}"
            try:
                projects.publish_exclusive(inside, name, content)
            except FileExistsError:
                continue
            return name
    raise FinThesisError("There are too many notebooks with this name.")


_SAVED = "notebooks/__marimo__/"


def ignore_saved(paths: ProjectPaths, project: projects.Project) -> None:
    """Keep marimo's saved outputs, which hold the data, out of the project's Git."""
    with WorkspaceOwnership(paths), ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        handle = os.open(".gitignore", flags, 0o644, dir_fd=folder)
        with os.fdopen(handle, "r+", encoding="utf-8") as file:
            file.seek(0)
            text = file.read()
            if _SAVED not in text.splitlines():
                file.write(("" if not text or text.endswith("\n") else "\n") + _SAVED + "\n")


# What a notebook that reads private data names: its folder, or the dataset.
# What Alpaca has for a US stock or ETF.
_STOCK_KINDS = ("bars", "trades", "quotes")
_PRIVATE = {"Alpaca": re.compile(r"alpaca/stock/")} | {
    name: re.compile(rf"downloads(-testing)?/{source}/|\b{source}/[a-z0-9-]+/")
    for source, name in MORE_NAMES.items()
}


class SavedOutputs(BaseModel):
    """What a notebook with Alpaca data has saved that would travel with it."""

    # The notebook file itself holds outputs.
    inside: bool
    # marimo's own saved copies, in the folder beside the notebooks.
    beside: bool
    # Whose data it is.
    source: str = "Alpaca"


class NotebookName(BaseModel):
    project: str
    file: str = Field(max_length=200)


def _read_notebook(paths: ProjectPaths, project: projects.Project, file: str) -> str:
    name = file.removeprefix("notebooks/")
    if name not in editors.notebooks(project):
        raise FinThesisError("Choose a notebook of that project.")
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=inside)
        with os.fdopen(handle, "rb") as opened:
            return opened.read(64 * 1024**2).decode("utf-8", errors="replace")


def _cells(text: str) -> tuple[dict[str, object], list[dict[str, object]]]:
    try:
        document = json.loads(text)
        cells = document["cells"]
        if not all(isinstance(cell, dict) for cell in cells):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("This notebook cannot be read.") from None
    return document, cells


def saved_outputs(paths: ProjectPaths, project: projects.Project, file: str) -> SavedOutputs:
    text = _read_notebook(paths, project, file)
    nothing = SavedOutputs(inside=False, beside=False)
    named = [source for source, found in _PRIVATE.items() if found.search(text)]
    if not named:
        return nothing
    name = file.removeprefix("notebooks/")
    beside = project.directory / "notebooks" / "__marimo__"
    stem = name.rsplit(".", 1)[0]
    return SavedOutputs(
        source=" and ".join(named),
        inside=name.endswith(".ipynb") and any(c.get("outputs") for c in _cells(text)[1]),
        beside=name.endswith(".py")
        and any(
            path.is_file()
            for pattern in (f"{stem}.html", f"{stem}.ipynb", f"session/{name}.json")
            for path in beside.glob(pattern)
        ),
    )


def without_outputs(paths: ProjectPaths, project: projects.Project, file: str) -> str:
    """A copy of a Jupyter notebook with no outputs. The original is not touched."""
    if not file.endswith(".ipynb"):
        raise FinThesisError("A marimo .py file holds no outputs: share that file alone.")
    document, cells = _cells(_read_notebook(paths, project, file))
    for cell in cells:
        if cell.get("cell_type") == "code":
            cell["outputs"], cell["execution_count"] = [], None
    # Widgets and other saved state can hold the data too.
    metadata = document.get("metadata")
    if isinstance(metadata, dict):
        kept = {k: v for k, v in metadata.items() if k in ("kernelspec", "language_info")}  # pyright: ignore[reportUnknownVariableType]
        document["metadata"] = kept
    stem = file.removeprefix("notebooks/").removesuffix(".ipynb")
    content = json.dumps(document, indent=1) + "\n"
    return publish_notebook(paths, project, f"{stem}-without-outputs", ".ipynb", content)


class OpenbbNotebook(BaseModel):
    project: str
    environment: str = Field(max_length=36)
    editor: editors.Editor = "marimo"
    # A topic and its source, or any call found by searching.
    topic: str = ""
    source: int = Field(default=0, ge=0)
    call: str = Field(default="", max_length=200)
    values: openbb.TopicValues = Field(default_factory=openbb.TopicValues)


class OpenbbStarted(BaseModel):
    project: str
    notebook: str


class CftcSearch(BaseModel):
    environment: str = Field(max_length=36)
    query: str = Field(min_length=1, max_length=64)


class OpenbbVersion(BaseModel):
    # None when the environment has no OpenBB.
    version: str | None


def _version(paths: ProjectPaths, environment: str) -> str | None:
    packages = env.details(paths, environment).packages
    return next((p.version for p in packages if p.name.lower() == "openbb"), None)


def openbb_notebook(context: ApplicationContext, body: OpenbbNotebook) -> OpenbbStarted:
    """A notebook that loads the table itself, in the environment that has OpenBB."""
    paths = context.paths
    project = projects.resolve(paths, body.project)
    version = _version(paths, body.environment)
    if not version:
        raise FinThesisError("Install OpenBB in that environment first.")
    if int(version.split(".")[0]) < openbb.NEEDS:
        raise FinThesisError(f"These calls need OpenBB {openbb.NEEDS}.0 or later, not {version}.")
    if body.call:
        found = next(
            (
                c
                for c in openbb.calls(paths, body.environment)
                if c.call == body.call and not is_off(c.call.split(".")[0])
            ),
            None,
        )
        if not found:
            raise FinThesisError("Your OpenBB has no such call.")
        text = openbb.any_code(found.call, found.required)
        base = found.call.replace(".", "-")
    else:
        topic = next((t for t in catalogue.load().topics if t.id == body.topic), None)
        if not topic or body.source >= len(topic.sources):
            raise FinThesisError("There is no such topic.")
        source = topic.sources[body.source]
        text = openbb.code(topic, source, body.values)
        base = f"{topic.id}-{source.call.split('.')[0]}"
    content = notebook.single(body.editor, text, "obb, table")
    name = publish_notebook(
        paths, project, base, ".py" if body.editor == "marimo" else ".ipynb", content
    )
    env.assign(paths, project, body.environment, name)
    return OpenbbStarted(project=project.id, notebook=name)


def make_notebook(
    context: ApplicationContext, store: Callable[[], Store]
) -> Callable[[GetJob], str]:
    def make(job: GetJob) -> str:
        # My data is built on this page, so it is not there yet when this is read.
        from forge.studio.my_data import IMPORT, with_call

        paths = context.paths
        if not job.project:
            raise FinThesisError("Choose a project.")
        project = projects.resolve(paths, job.project)
        data = store()
        sources: list[notebook.Source] = []
        # Read by name, in the Standard format.
        standard: list[tuple[str, str]] = []
        maker = adapters.standard(context)
        for part in job.parts:
            folder = data.folder("raw", part.dataset)
            # A source may have had nothing for these days, so there is no dataset.
            if part.state != "done" or not (folder / "dataset.json").is_file():
                continue
            first, last = job.first, job.last
            if job.one_day:
                first = last = _latest(data, part.dataset, job.last)
            if part.standard and not job.question:
                offer = maker.offer(data.load(part.dataset, "raw"))
                called = "book" if part.data == "order-book" else part.data
                note = _NOTE + (f" Only the Original has {offer.only}." if offer else "")
                standard.append((called, f"{note}\n{_standard(part.dataset, first, last)}"))
                continue
            sources.append(notebook.Source(part.target, folder, first, last, part.data))
        if not sources and not standard:
            return ""
        if job.question:
            content = questions.content(job.question, job.editor, sources)
        elif sources:
            content = notebook.content(job.editor, sources, compare=job.compare)
        else:
            called, text = standard.pop(0)
            note, call = text.split("\n")
            code = f"{IMPORT}\n\n{note}\n{called} = {call}\n{called}.head(1000).collect()"
            content = notebook.single(job.editor, code, f"data, {called}")
        for called, text in standard:
            call = text.split("\n")[1]
            content, _, _ = with_call(content, job.editor == "marimo", call, called)
        if any(source == "alpaca" or source in MORE_NAMES for source in job.sources):
            ignore_saved(paths, project)
        symbol = re.sub(r"[^a-z0-9]+", "-", job.parts[0].target.symbol.lower()).strip("-")
        base = f"{job.parts[0].data}-{job.source}-{symbol}"
        if job.question:
            base = f"{job.question}-{job.source}-{symbol}"
        if job.compare:
            names = dict.fromkeys(part.target.symbol.lower() for part in job.parts)
            base = "compare-" + re.sub(r"[^a-z0-9]+", "-", "-".join(names))[:80].strip("-")
        suffix = ".py" if job.editor == "marimo" else ".ipynb"
        return publish_notebook(paths, project, base, suffix, content)

    def _latest(data: Store, name: str, until: date) -> date:
        """For one day: the day that was fetched."""
        files = data.load(name, "raw").latest.files
        last = max((f.end_time for f in files if f.end_time is not None), default=None)
        return until if last is None else min(until, _day(last))

    return make


_NOTE = "# The Standard format."


def _standard(name: str, first: date, last: date) -> str:
    return f'data("{name}", start="{first}", end="{last + timedelta(days=1)}")'


def _day(ns: int) -> date:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(ns // 1_000_000_000, UTC).date()


def note_use(
    context: ApplicationContext, store: Callable[[], Store]
) -> Callable[[GetJob, GetPart], None]:
    def used(job: GetJob, part: GetPart) -> None:
        data = store()
        if not (data.folder("raw", part.dataset) / "dataset.json").is_file():
            return
        if job.then == "notebook" and job.project:
            use.record(data, projects.resolve(context.paths, job.project), part.dataset)
        else:
            data.mark(part.dataset, "raw", keep=True)
            if use.twin(data, part.dataset):
                data.mark(part.dataset, "canonical", keep=True)

    return used


def queue(
    context: ApplicationContext, alpaca_key: Callable[[], Key | None] = lambda: None
) -> Queue:
    testing = context.testing

    def store() -> Store:
        return Store(context.paths, testing=testing)

    class _Queue(Queue):
        def _run(self, job: GetJob) -> None:
            # A thread does not inherit which registry Studio was opened on.
            with database_environment(testing=testing):
                super()._run(job)

    return _Queue(
        context.paths.data_root,
        store,
        folder="downloads-testing" if testing else "downloads",
        notebook=make_notebook(context, store),
        used=note_use(context, store),
        alpaca_key=alpaca_key,
        standard=adapters.standard(context),
        settings=context.settings.http,
    )


class OnlyDataset(BaseModel):
    """A dataset that only the project being deleted uses."""

    name: str
    bytes: str


class ProjectData:
    """The data side of deleting a project. When in doubt, the data is kept."""

    def __init__(
        self, context: ApplicationContext, downloads: Queue, other_downloads: Callable[[], bool]
    ) -> None:
        self.context = context
        self.downloads = downloads
        self.other_downloads = other_downloads

    def store(self) -> Store:
        return Store(self.context.paths, testing=self.context.testing)

    def busy(self) -> set[str] | None:
        """The datasets being written; None when that cannot be told."""
        return None if self.other_downloads() else self.downloads.busy_datasets()

    def offered(self, project: projects.Project) -> list[use.Offered]:
        try:
            others = projects.discover(self.context.paths).projects
            # A project used where it is keeps its code outside its folder.
            elsewhere = tuple(
                imported.files_root(other)
                for other in others
                if other.id != project.id and imported.record(other)
            )
        except (FinThesisError, OSError):
            return []
        return use.offered(self.context.paths, self.store(), project, self.busy(), elsewhere)

    def delete(self, chosen: list[use.Offered]) -> str:
        """Delete what was offered a moment ago; say what could not be."""
        busy = self.busy()
        done = 0
        kept: list[str] = []
        for item in chosen:
            if busy is None or item.name in busy:
                kept.append(f"{item.name} (a download is using it)")
                continue
            try:
                if use.twin(self.store(), item.name):
                    self.store().delete(item.name, "canonical", self.context.paths.data_root)
                self.store().delete(item.name, "raw", self.context.paths.data_root)
                done += 1
            except (FinThesisError, OSError) as error:
                kept.append(f"{item.name} ({error})")
        said = f"{done} {'dataset' if done == 1 else 'datasets'} deleted."
        return said + (f" Kept: {', '.join(kept)}." if kept else "")


def router(context: ApplicationContext, downloads: Queue) -> APIRouter:
    api = APIRouter(prefix="/get-data")
    api.include_router(more_sources.router(context, downloads))
    saved = Saved(context.paths.data_root)
    listed = markets.Saved(context.paths.data_root)

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(409, str(error))

    @api.get("")
    def offered() -> catalogue.GetCatalogue:
        return catalogue.load()

    maker = adapters.standard(context)

    @api.get("/standard")
    def standard_format() -> StandardTable:
        return standard_table(maker)

    @api.get("/inside")
    def look_inside(
        source: str,
        kind: str,
        type: str = "",
        category: str = "",
        step: str = "",
        base: str = "",
        quote: str = "",
        files: int | None = Query(default=None, ge=1),
        size: int | None = Query(default=None, ge=1),
        sets: int = Query(default=1, ge=1),
    ) -> inside.Told | None:
        """What the files of a source are. Our own words: the source is not asked."""
        one = inside.Asked(source, kind, type, category, step, base, quote)
        about, amounts = inside.describe(one), inside.amounts(one, files, size, sets=sets)
        return inside.Told(about=about, amounts=amounts) if about and amounts else None

    @api.get("/outputs")
    def outputs(project: str, file: str) -> SavedOutputs:
        try:
            return saved_outputs(context.paths, projects.resolve(context.paths, project), file)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/outputs/remove")
    def remove_outputs(body: NotebookName) -> OpenbbStarted:
        try:
            project = projects.resolve(context.paths, body.project)
            name = without_outputs(context.paths, project, body.file)
            return OpenbbStarted(project=project.id, notebook=name)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/openbb")
    def installed(environment: str) -> OpenbbVersion:
        try:
            return OpenbbVersion(version=_version(context.paths, environment))
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/openbb/calls")
    def calls(environment: str, search: str = "") -> list[openbb.OpenbbCall]:
        try:
            return openbb.search(openbb.calls(context.paths, environment), search[:100])
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    @api.post("/openbb/markets")
    def cftc(body: CftcSearch) -> list[openbb.CftcMarket]:
        try:
            return openbb.cftc_markets(context.paths, body.environment, body.query)
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    @api.post("/openbb/notebook")
    def topic_notebook(body: OpenbbNotebook) -> OpenbbStarted:
        try:
            return openbb_notebook(context, body)
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    @api.get("/instruments")
    def found(search: str = "", id: str = "", kind: str = "") -> list[GetInstrument]:
        chosen = [one for one in id.split(",") if one]
        crypto = instruments(saved.snapshot(), search, chosen)
        if kind not in _STOCK_KINDS and not any(one.startswith("stock|") for one in chosen):
            return crypto
        shares = stocks(listed, search, chosen)
        # A company's own symbol, typed exactly, comes before coins that look like it.
        word = search.strip().upper()
        exact = [s for s in shares if s.targets["alpaca"].symbol == word]
        return [*exact, *crypto, *(s for s in shares if s not in exact)]

    @api.get("/queue")
    def jobs() -> GetQueue:
        return GetQueue(jobs=downloads.jobs())

    @api.post("/queue")
    def get(body: GetRequest) -> GetJob:
        if body.source not in NAMES or any(t.source != body.source for t in body.targets):
            raise refuse(FinThesisError("Every instrument must be of the chosen source."))
        if body.last < body.first:
            raise refuse(FinThesisError("The last day is before the first."))
        if body.then == "notebook" and not body.project:
            raise refuse(FinThesisError("Choose a project for the notebook."))
        split = body.source == "alpaca" and body.adjustment == "split"
        parts = parts_of(
            body.source,
            body.targets,
            body.kinds,
            body.interval,
            split=f"-split-{body.first}-{body.last}" if split else "",
        )
        if not parts:
            raise refuse(FinThesisError(f"{NAMES[body.source]} does not have this."))
        job = GetJob(
            source=body.source,
            parts=parts,
            first=body.first,
            last=body.last,
            one_day=body.one_day,
            then=body.then,
            project=body.project,
            editor=body.editor,
            standard=body.standard,
            ask=body.ask,
        )
        try:
            return downloads.add(job)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/queue/{job_id}/continue")
    def resume(job_id: str, confirmed: bool = False) -> GetJob:
        try:
            return downloads.resume(job_id, confirmed=confirmed)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/queue/{job_id}/stop")
    def stop(job_id: str) -> GetJob:
        try:
            return downloads.stop(job_id)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/queue/{job_id}/dismiss")
    def dismiss(job_id: str) -> GetQueue:
        try:
            downloads.dismiss(job_id)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None
        return GetQueue(jobs=downloads.jobs())

    return api
