"""One row for one thing on My data: an original with its standard format.

A row is made from ``dataset.json`` and the sizes and times of its files. What was
read is remembered until dataset.json changes, so that a long list stays quick.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel

from forge.datastore import coverage
from forge.datastore.coverage import Coverage, Run
from forge.datastore.store import MANIFEST, Dataset, File, Store, StoreError
from forge.getdata import standard, use
from forge.getdata.targets import ALL_NAMES
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

MINE = "my-files"

# A type's first part, what it is called, and whether there is a standard format.
_KINDS: tuple[tuple[str, str, bool], ...] = (
    ("option-trades", "Option trades", True),
    ("option-volatility", "Option volatility", True),
    ("option-chain", "Option chain", True),
    ("trades", "Trades", True),
    ("order-book", "Order book", True),
    ("depth", "Order book", True),
    ("orders", "Every order", True),
    ("bars", "Bars", True),
    ("mark", "Mark price", True),
    ("index", "Index price", True),
    ("prices", "Mark and index prices", True),
    ("funding", "Funding", True),
    ("open-interest", "Open interest", True),
    ("long-short", "Long/short ratio", True),
    ("quotes", "Best price", True),
    ("liquidations", "Liquidations", True),
)
_STEP = re.compile(r"(?:^|-)(\d{1,3})(s|m|h|d|w)(?:-|$)")
_UNITS = {"s": "second", "m": "minute", "h": "hour", "d": "day", "w": "week"}
_PLACES = {
    **ALL_NAMES,
    MINE: "My files",
    "openbb": "OpenBB",
    "ccxt": "CCXT",
    "deribit": "Deribit",
    "databento": "Databento",
}
_WORDS = {"stock": "", "etf": "", "index": "index", "forex": "", "other": ""}


class MyDays(BaseModel):
    """A run of days, both ends included."""

    first: date
    last: date


class MyNothing(MyDays):
    # The day the source was asked and had nothing.
    asked: date


class MyUser(BaseModel):
    id: str
    name: str


class MyRow(BaseModel):
    # ``raw/<name>``, or ``canonical/<name>`` when there is no original.
    id: str
    name: str
    market: str
    kind: str
    step: str
    source: str
    source_name: str
    # Perpetual, spot and so on; empty when it is not known.
    instrument: str
    first: date | None
    last: date | None
    original: list[MyDays] | None
    # None when this kind of data needs no conversion.
    standard: list[MyDays] | None
    # Whether missing days can be known at all.
    known: bool
    # None when only the dates are known, not how many days are inside them.
    days: int | None
    of: int | None
    missing: list[MyDays]
    nothing: list[MyNothing]
    deleted: list[MyDays]
    bytes: int
    format: Literal["original", "partly", "converted", "none"]
    state: Literal["ready", "missing", "changed"]
    projects: list[MyUser]


class MyRows(BaseModel):
    rows: list[MyRow]
    # Every file once, also when several datasets share it.
    bytes: int
    free: int
    # Files that a deletion which stopped halfway left behind.
    leftovers: int
    leftover_bytes: int
    # Datasets whose dataset.json is gone or cannot be read.
    unreadable: list[str]


class Held(NamedTuple):
    dataset: Dataset
    coverage: Coverage


class Reader:
    """Reads dataset.json files, and again only when one has changed."""

    def __init__(self, store: Callable[[], Store]) -> None:
        self.store = store
        self._seen: dict[Path, tuple[tuple[int, int], Held]] = {}

    def held(self, kind: str, name: str) -> Held:
        store = self.store()
        manifest = store.folder(kind, name) / MANIFEST
        try:
            found = manifest.stat()
        except OSError:
            raise StoreError(f"{name} is no longer on the list.") from None
        stamp = (found.st_mtime_ns, found.st_size)
        known = self._seen.get(manifest)
        if known and known[0] == stamp:
            return known[1]
        dataset = store.load(name, kind)
        held = Held(dataset, coverage.coverage(dataset))
        self._seen[manifest] = (stamp, held)
        return held

    def every(self) -> tuple[dict[tuple[str, str], Held], list[str]]:
        """All datasets, and the names of those that cannot be read."""
        # From the folders, which are the truth: the database can be behind after a
        # stop, or be gone.
        found: dict[tuple[str, str], Held] = {}
        lost: list[str] = []
        for kind, name in self.store().names():
            try:
                found[kind, name] = self.held(kind, name)
            except (StoreError, OSError):
                lost.append(name)
        return found, sorted(set(lost))


class Pair(NamedTuple):
    original: Held | None
    standard: Held | None

    @property
    def main(self) -> Held:
        found = self.original or self.standard
        assert found
        return found

    @property
    def id(self) -> str:
        return f"{self.main.dataset.kind}/{self.main.dataset.name}"

    @property
    def both(self) -> list[Held]:
        return [held for held in self if held]


def pairs(every: dict[tuple[str, str], Held]) -> list[Pair]:
    """An original and its standard format together, when that is certain."""
    claims: dict[str, list[str]] = {}
    for (kind, name), held in every.items():
        if kind != "canonical":
            continue
        made = {str(m.get("name")) for m in held.dataset.latest.made_from}
        known = {m for m in made if ("raw", m) in every}
        # What it was made from says more than an equal name.
        if len(known) == 1 and known == made:
            original = known.pop()
        elif not known and ("raw", name) in every:
            original = name
        else:
            continue
        if every["raw", original].dataset.source == held.dataset.source:
            claims.setdefault(original, []).append(name)
    joined = {original: names[0] for original, names in claims.items() if len(names) == 1}
    taken = set(joined.values())
    found: list[Pair] = []
    for (kind, name), held in every.items():
        if kind == "raw":
            found.append(Pair(held, every["canonical", joined[name]] if name in joined else None))
        elif name not in taken:
            found.append(Pair(None, held))
    return found


def _type(dataset: Dataset) -> str:
    """``bybit.mark_price_bars`` is a mark price like any other."""
    return dataset.type.rsplit(".", 1)[-1].replace("_", "-").lower()


def kind_of(dataset: Dataset) -> tuple[str, bool]:
    """What the data is called, and whether a standard format exists for it."""
    found = _type(dataset)
    for start, name, convertible in _KINDS:
        if found == start or found.startswith(start + "-"):
            return name, convertible
    words = found.replace("-", " ").strip()
    return words[:1].upper() + words[1:], False


def _step(dataset: Dataset) -> str:
    kind = kind_of(dataset)[0]
    if kind not in ("Bars", "Mark price", "Index price", "Open interest", "Long/short ratio"):
        return ""
    found = _STEP.search(_type(dataset)) or _STEP.search(dataset.name.rsplit("/", 1)[-1])
    if not found:
        return ""
    number, unit = int(found[1]), _UNITS[found[2]]
    split = ", adjusted for splits" if "-split-" in dataset.type else ""
    return f"{number} {unit}{'' if number == 1 else 's'}{split}"


def market_of(dataset: Dataset) -> str:
    """``BTC/USDT perpetual``, or the user's own name for their files."""
    titles: list[str] = []
    for market in dataset.markets:
        word = _WORDS.get(market.instrument, market.instrument)
        if market.instrument == "option":
            title = f"{market.base or market.symbol} options"
        elif market.base and market.quote and market.instrument not in ("stock", "etf"):
            title = f"{market.base}/{market.quote} {word}".strip()
            if market.settle not in (None, market.quote) and market.instrument != "spot":
                title += f", paid in {market.settle}"
        else:
            title = f"{market.symbol} {word}".strip()
        if title not in titles:
            titles.append(title)
    if titles:
        return titles[0] + (f" and {len(titles) - 1} more" if len(titles) > 1 else "")
    said = (dataset.model_extra or {}).get("title")
    if isinstance(said, str) and said.strip():
        return said.strip()
    parts = dataset.name.split("/")
    inside = [p for p in parts[1:-1] or parts[-1:] if p]
    words = " ".join(inside).replace("-", " ")
    return words[:1].upper() + words[1:]


def source_name(source: str) -> str:
    words = source.replace("-", " ")
    return _PLACES.get(source, words[:1].upper() + words[1:])


def _runs(runs: list[Run]) -> list[MyDays]:
    return [MyDays(first=a, last=b) for a, b in coverage.dates(runs)]


def _format(pair: Pair, convertible: bool) -> Literal["original", "partly", "converted", "none"]:
    if not pair.standard:
        return "original" if convertible else "none"
    if not pair.original:
        return "converted"
    left = coverage.without(pair.original.coverage.days, pair.standard.coverage.days)
    if standard.noted(pair.standard.dataset):
        # It says which files it was made from, so a corrected one is noticed too.
        original, made = pair.original.dataset, pair.standard.dataset
        return "partly" if standard.left(original, made) else "converted"
    if coverage.is_us_stock(pair.original.dataset):
        left = [(d, d) for a, b in left for d in range(a, b + 1) if not coverage.us_closed(d)]
    return "partly" if left else "converted"


def users(paths: ProjectPaths) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The projects there are, and which datasets each one lists."""
    found = projects.discover(paths).projects
    named: dict[str, list[str]] = {}
    for project in found:
        try:
            for name in use.listed(project):
                named.setdefault(name, []).append(project.id)
        except FinThesisError:
            continue
    return {project.id: project.name for project in found}, named


def used_by(pair: Pair, there: dict[str, str], named: dict[str, list[str]]) -> list[MyUser]:
    ids = dict.fromkeys(
        identity
        for held in pair.both
        for identity in (
            *(p["id"] for p in use.recorded(held.dataset.model_extra)),
            *named.get(held.dataset.name, []),
        )
    )
    return [MyUser(id=i, name=there[i]) for i in ids if i in there]


def _files(store: Store, held: Held) -> list[tuple[Path, File, bool]]:
    """Every file of every version, and whether the newest version has it."""
    latest = held.dataset.latest
    seen: dict[str, tuple[Path, File, bool]] = {}
    for version in [latest, *held.dataset.versions]:
        for file in version.files:
            if file.path not in seen:
                path = store.location(held.dataset, file)
                seen[file.path] = (path, file, version is latest)
    return list(seen.values())


def row(
    store: Store,
    pair: Pair,
    there: dict[str, str],
    named: dict[str, list[str]],
    sizes: dict[str, int] | None = None,
) -> MyRow:
    """``sizes`` collects each file once, for the total of all rows."""
    main = pair.main
    dataset, days = main.dataset, main.coverage
    name, convertible = kind_of(dataset)
    state: Literal["ready", "missing", "changed"] = "ready"
    mine: dict[str, int] = {}
    for held in pair.both:
        for path, file, newest in _files(store, held):
            try:
                found = path.stat()
            except OSError:
                if newest:
                    state = "missing"
                continue
            mine[str(path)] = found.st_size
            differs = found.st_size != file.bytes or found.st_mtime_ns != file.mtime_ns
            if newest and differs and state == "ready":
                state = "changed"
    if sizes is not None:
        sizes.update(mine)
    every = coverage.merged(run for held in pair.both for run in held.coverage.days)
    ends = coverage.dates([(every[0][0], every[-1][1])])[0] if every else (None, None)
    markets = {m.instrument for m in dataset.markets} - {"other"}
    converted = pair.standard.coverage.days if pair.standard else []
    counted = days.open_days if days.exact and days.days else None
    return MyRow(
        id=pair.id,
        name=dataset.name,
        market=market_of(dataset),
        kind=name,
        step=_step(dataset),
        source=dataset.source,
        source_name=source_name(dataset.source),
        instrument=markets.pop() if len(markets) == 1 else "",
        first=ends[0],
        last=ends[1],
        original=_runs(days.days) if pair.original else None,
        standard=_runs(converted) if convertible or pair.standard else None,
        known=days.known,
        days=counted,
        of=counted + coverage.count(days.missing) if counted is not None and days.missing else None,
        missing=_runs(days.missing),
        nothing=[
            MyNothing(first=date.fromordinal(n.first), last=date.fromordinal(n.last), asked=n.asked)
            for n in days.nothing
        ],
        deleted=_runs(days.deleted),
        bytes=sum(mine.values()),
        format=_format(pair, convertible),
        state=state,
        projects=used_by(pair, there, named),
    )


def free_space(folder: Path) -> int:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return shutil.disk_usage(folder).free


def rows(paths: ProjectPaths, reader: Reader) -> MyRows:
    every, lost = reader.every()
    store = reader.store()
    there, named = users(paths)
    sizes: dict[str, int] = {}
    try:
        left = store.leftovers()
    except (StoreError, OSError):
        left = {}
    found = [row(store, pair, there, named, sizes) for pair in pairs(every)]
    return MyRows(
        rows=found,
        bytes=sum(sizes.values()),
        free=free_space(paths.data_root),
        leftovers=len(left),
        leftover_bytes=sum(left.values()),
        unreadable=lost,
    )


def find(reader: Reader, identity: str) -> Pair:
    """The row with this id; an address of a standard format opens the row it is in."""
    kind, _, name = identity.partition("/")
    every, _ = reader.every()
    for pair in pairs(every):
        if any((h.dataset.kind, h.dataset.name) == (kind, name) for h in pair.both):
            return pair
    raise StoreError("This is no longer on the list.")
