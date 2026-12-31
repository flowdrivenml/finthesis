"""What is inside the files of My data: columns, files and a summary.

A package's own table of contents is read when it is shown. Rows are only known after
reading a whole file, so that is done in the background after a download, once for each
file, and kept in ``dataset.json``. Older data is counted only when the user asks.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from forge.datastore import coverage, packages
from forge.datastore.packages import Counted
from forge.datastore.store import Dataset, File, Store, StoreError
from forge.getdata import engine, inside, notebook
from forge.getdata.inside import Column
from forge.studio.my_target import reads_as, target_of

PAGE = 50
# Files are counted one after the other, whatever was downloaded.
_ALONE = threading.Lock()


# The columns of our own standard formats, in plain words.
_MAIN = "event_time side price size open high low close volume rate bid_price ask_price kind"
_WORDS = {
    "market": "Our name of the market",
    "event_time": "When it happened, or when a bar starts",
    "receive_time": "When it was received, if the source says it",
    "trade_id": "The number of the trade",
    "side": "Who did not wait, or which side of the book",
    "price": "Price",
    "size": "How much. In a book, 0 means that the price is gone",
    "size_unit": "What size counts: the coin, money or contracts",
    "trade_count": "How many trades are in this row",
    "is_block": "Whether it was a large trade agreed in private",
    "kind": "What kind of row this is",
    "message_id": "Rows of one message share this number",
    "sequence": "The source's own number for the order of messages",
    "bid_price": "The most someone would pay",
    "bid_size": "How much they want",
    "ask_price": "The least someone would sell for",
    "ask_size": "How much they offer",
    "interval": "How long a bar is",
    "open": "First price",
    "high": "Highest price",
    "low": "Lowest price",
    "close": "Last price",
    "volume": "How much was traded",
    "volume_unit": "What volume counts",
    "rate": "The funding rate. 0.0001 is 0.01%",
    "interval_hours": "Hours between two payments",
    "funding_time": "When it is paid",
    "liquidation_id": "The number of the forced closing",
    "order_id": "The number of the order",
    "owner": "Whose order it is, where the source says it",
    "reason": "Why an order went: filled or cancelled",
    "price_currency": "The money the prices are in",
    "mark_price": "The fair price by the exchange",
    "underlying_price": "The price of what the option is on",
    "bid_iv": "Expected movement in a year, at the price to sell. 0.65 is 65%",
    "ask_iv": "The same, at the price to buy",
    "mark_iv": "The same, at the fair price",
    "delta": "How much the price moves when the underlying moves by 1",
    "gamma": "How fast delta changes",
    "vega": "How much the price moves with the expected movement",
    "theta": "How much the price loses with time",
    "rho": "How much the price moves with the interest rate",
    "open_interest": "How many contracts are open",
    "open_interest_unit": "What that counts",
}


@lru_cache(maxsize=1)
def standard() -> dict[str, Column]:
    main = _MAIN.split()
    return {
        name: Column(
            name=name,
            means=means,
            main=main.index(name) + 1 if name in main else 0,
            unit="UTC" if name.endswith("_time") else "",
        )
        for name, means in _WORDS.items()
    }


class MyFileInside(BaseModel):
    path: str
    name: str
    bytes: str
    # What the package holds: the first names, and how many there are.
    names: list[str]
    files: int
    opened: str | None
    rows: str | None
    first: date | None
    last: date | None
    problem: str


class MyFiles(BaseModel):
    files: list[MyFileInside]
    total: int
    # Where the next page starts.
    more: int | None


class MyGap(BaseModel):
    """The first and last row that is not there, as whole nanoseconds."""

    first: str
    last: str


class MyInside(BaseModel):
    """The summary of one format of a dataset."""

    package: str
    # In plain words, when we know these files.
    holds: str
    row: str
    how: str
    traps: list[str]
    # Columns the files are known to have, and those nobody explains.
    known: int
    files: int
    counted: int
    bytes: str
    # Sums over the counted files. None until one is counted.
    opened: str | None
    rows: str | None
    # Files whose rows cannot be counted, and those that did not open.
    rowless: int
    problems: list[str]
    # Rows that must be there and are not. None when that was not looked at.
    missing: int | None
    gaps: list[MyGap]
    # Why some rows can be missing without a mistake, or why it was not looked at.
    missing_note: str
    checked: Literal["source", "opened", "part", "not"]
    checked_text: str
    memory: str
    warn: bool


def _asked(dataset: Dataset) -> inside.Asked | None:
    found = reads_as(dataset)
    return inside.asked(*found) if found else None


def names_of(dataset: Dataset) -> list[str]:
    """The columns of an original without a heading row, from the source's words."""
    found = target_of(dataset)
    return notebook.columns(found[0], found[2]) if found else []


def meanings(dataset: Dataset) -> dict[str, Column]:
    return standard() if dataset.kind == "canonical" else inside.meanings(_asked(dataset))


def counted(store: Store, dataset: Dataset, file: File) -> Counted | None:
    """What was seen in a file, while the file is still the same."""
    try:
        seen = Counted.model_validate(coverage.extra(file, "inside"))
        now = store.location(dataset, file).stat()
    except (ValidationError, OSError):
        return None
    return seen if (seen.bytes, seen.mtime_ns) == (now.st_size, now.st_mtime_ns) else None


def files(store: Store, dataset: Dataset, start: int) -> MyFiles:
    every = sorted(dataset.latest.files, key=lambda f: (f.start_time or 0, f.path))
    found: list[MyFileInside] = []
    for file in every[start : start + PAGE]:
        path = store.location(dataset, file)
        seen = counted(store, dataset, file)
        listed = packages.listing(path)
        touched = coverage.touched(file)
        days = coverage.dates([touched]) if touched else []
        opened = seen.opened if seen and seen.opened is not None else listed.opened
        rows = seen.rows if seen else file.rows
        found.append(
            MyFileInside(
                path=str(path),
                name=packages.plain(path.name),
                bytes=str(file.bytes),
                names=(seen.names if seen and seen.names else listed.names),
                files=seen.files if seen and seen.files else listed.files,
                opened=None if opened is None else str(opened),
                rows=None if rows is None else str(rows),
                first=days[0][0] if days else None,
                last=days[0][1] if days else None,
                problem=(seen.problem if seen else "") or listed.problem,
            )
        )
    more = start + PAGE
    return MyFiles(files=found, total=len(every), more=more if more < len(every) else None)


def _checked(
    store: Store, dataset: Dataset, seen: list[Counted | None]
) -> tuple[Literal["source", "opened", "part", "not"], str]:
    every = dataset.latest.files
    theirs = sum(bool(coverage.extra(file, "source_checksum")) for file in every)
    fine = sum(s is not None and not s.problem for s in seen)
    if any(s is not None and s.problem for s in seen):
        return "part", "Some files do not open. See them under Files."
    if theirs == len(every):
        return "source", "Each file matched the checksum of its source when it arrived."
    if fine == len(every):
        said = "Every file opens to its end. The source gives no checksum to compare with."
        return "opened", said if not theirs else "Every file opens to its end."
    if fine:
        return "part", f"{fine} of {len(every)} files were opened to their end."
    return "not", "Not yet. Counting the rows also checks that every file opens."


def summary(store: Store, dataset: Dataset) -> MyInside:
    one = _asked(dataset) if dataset.kind == "raw" else None
    said = inside.describe(one) if one else None
    every = dataset.latest.files
    seen = [counted(store, dataset, file) for file in every]
    done = [s for s in seen if s]
    sizes = [s.opened for s in done if s.opened is not None]
    rows = [s.rows for s in done if s.rows is not None]
    looked = [s for s in done if s.missing is not None]
    step = inside.step(one)
    note = ""
    if step and len(looked) == len(every):
        note = "This source writes a row also when nobody trades."
    elif one and one.kind == "bars" and not step:
        note = "Not looked at. A time without a trade can have no bar, and that is not a mistake."
    opened = sum(sizes) if len(sizes) == len(every) else None
    reads = inside.loads(one)
    largest = max(sizes, default=0) if opened is not None else None
    if largest is not None and reads == "day" and len(every) > 1:
        # One day can be spread over several files.
        spread = len(every) / max(1, coverage.count(coverage.coverage(dataset).days))
        largest *= max(1, round(spread + 0.4))
    fits = inside.fits(reads, opened, opened if reads == "all" else largest, inside.memory())
    state, text = _checked(store, dataset, seen)
    return MyInside(
        package=said.package if said else dataset.format.upper(),
        holds=said.plain if said else "",
        row=said.row if said else "",
        how=said.how if said else "",
        traps=said.traps if said else [],
        known=sum(bool(c.means) for c in said.columns) if said else 0,
        files=len(every),
        counted=len(done),
        bytes=str(sum(file.bytes for file in every)),
        opened=str(sum(sizes)) if sizes else None,
        rows=str(sum(rows)) if rows else None,
        rowless=sum(s.rows is None and not s.problem for s in done),
        problems=list(dict.fromkeys(s.problem for s in done if s.problem))[:5],
        missing=sum(s.missing or 0 for s in looked) if len(looked) == len(every) else None,
        gaps=[MyGap(first=str(g.first), last=str(g.last)) for s in looked for g in s.gaps][:20],
        missing_note=note,
        checked=state,
        checked_text=text,
        memory=fits.text if one or opened is not None else "",
        warn=fits.warn,
    )


def count(
    store: Callable[[], Store],
    dataset: Dataset,
    stopped: Callable[[], bool],
    shown: Callable[[int, int], None],
) -> None:
    """Read each file that was not read yet, and keep what was found after each one."""
    data = store()
    one = _asked(dataset) if dataset.kind == "raw" else None
    step, names = inside.step(one), names_of(dataset)
    time = _time_of(dataset) if step else ""
    left = [f for f in dataset.latest.files if counted(data, dataset, f) is None]
    before = len(dataset.latest.files) - len(left)
    shown(before, before + len(left))
    # One download can bring many datasets; their files are still read one at a time.
    while not _ALONE.acquire(timeout=0.2):
        if stopped():
            raise engine.Stopped
    try:
        for number, file in enumerate(left, before + 1):
            if stopped():
                raise engine.Stopped
            path: Path = data.location(dataset, file)
            known = file.start_time is not None and file.end_time is not None
            try:
                seen = packages.count(
                    path,
                    stopped=stopped,
                    time=time,
                    names=names,
                    step=step,
                    span=(file.start_time or 0, file.end_time or 0) if known else None,
                )
            except packages.Stopped:
                raise engine.Stopped from None
            except OSError:
                continue  # It is not where it was. The page says that already.
            try:
                data.tell(dataset.name, dataset.kind, {file.fingerprint: seen.model_dump()})
            except StoreError:
                return  # It was deleted in the meantime.
            shown(number, before + len(left))
    finally:
        _ALONE.release()


def _time_of(dataset: Dataset) -> str:
    found = target_of(dataset)
    return notebook.time_column(found[0], found[2]) if found else ""
