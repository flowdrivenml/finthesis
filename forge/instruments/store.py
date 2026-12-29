"""One Parquet file per exchange, and its history."""

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import polars as pl

from forge.instruments.model import (
    COLUMNS,
    CRYPTO,
    EXCHANGES,
    GONE,
    HISTORY,
    SCHEMA,
    Row,
)
from forge.instruments.values import array, obj, same
from forge.shared.switched_off import is_off

_META = "finthesis"
# A section that loses more than this many, and more than this share, keeps its old list.
_DROP, _SHARE = 20, 0.2


def folder(data_root: Path) -> Path:
    return data_root / "instruments"


def path_of(data_root: Path, exchange: str) -> Path:
    """Our own exchanges have their files here, those through CCXT one folder down."""
    if exchange in EXCHANGES:
        return folder(data_root) / f"{exchange}.parquet"
    if not (exchange.isascii() and exchange.isalnum()):
        raise ValueError(f"Not an exchange name: {exchange}")
    return folder(data_root) / "ccxt" / f"{exchange}.parquet"


@dataclass
class Chosen:
    """What the user chose for CCXT."""

    environment: str | None = None
    exchanges: list[str] = field(default_factory=list[str])


def _chosen_file(data_root: Path) -> Path:
    return folder(data_root) / "ccxt" / "chosen.json"


def chosen(data_root: Path) -> Chosen:
    try:
        saved = obj(json.loads(_chosen_file(data_root).read_bytes()))
    except (OSError, ValueError):
        return Chosen()
    environment = saved.get("environment")
    names = [
        name
        for name in array(saved.get("exchanges"))
        if isinstance(name, str)
        and name.isascii()
        and name.isalnum()
        and name not in EXCHANGES
        and not is_off(name)
    ]
    return Chosen(environment if isinstance(environment, str) else None, names)


def choose(
    data_root: Path,
    *,
    environment: str | None = None,
    add: Sequence[str] = (),
    remove: Sequence[str] = (),
) -> Chosen:
    """Add or remove CCXT exchanges. Removing one leaves its file."""
    current = chosen(data_root)
    kept = [
        name
        for name in dict.fromkeys((*current.exchanges, *add))
        if name not in remove and not is_off(name)
    ]
    result = Chosen(environment or current.environment, kept)
    target = _chosen_file(data_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=target.parent, suffix=".tmp", delete=False) as pending:
        json.dump(asdict(result), pending)
    os.replace(pending.name, target)
    return result


def shown(data_root: Path) -> dict[str, str]:
    """Every exchange on show and its name: our own, then those chosen through CCXT."""
    found = {name: said for name, said in EXCHANGES.items() if not is_off(name)}
    for name in chosen(data_root).exchanges:
        found[name] = label(data_root, name)
    return found


def label(data_root: Path, exchange: str) -> str:
    """The name of an exchange read through CCXT, as CCXT last gave it."""
    saved = read_meta(path_of(data_root, exchange)).get("label")
    return str(saved) if saved else exchange.title()


def read_meta(path: Path) -> dict[str, object]:
    try:
        return obj(json.loads(pl.read_parquet_metadata(path).get(_META, "{}")))
    except (OSError, ValueError, pl.exceptions.PolarsError):
        return {}


_TIMES = [name for name, kind in COLUMNS.items() if kind == "time"]


def load(path: Path) -> pl.DataFrame:
    """A saved file with every column, also one written before some of them."""
    table = pl.read_parquet(path)
    if "source" not in table.columns:
        table = table.with_columns(source=pl.lit("exchange", pl.String))
    absent = [name for name in SCHEMA if name not in table.columns]
    table = table.with_columns(pl.lit(None, SCHEMA[name]).alias(name) for name in absent)
    return table.with_columns(pl.col("market").fill_null(CRYPTO)).select(list(SCHEMA))


def read_rows(path: Path) -> list[Row]:
    """Every row, with times as nanoseconds. A file that cannot be read is an error."""
    if not path.exists():
        return []
    return load(path).with_columns(pl.col(_TIMES).cast(pl.Int64)).to_dicts()


def write(path: Path, rows: list[Row], meta: Mapping[str, object]) -> None:
    """Replace the file in one step."""
    stored = pl.Schema({n: pl.Int64() if n in _TIMES else t for n, t in SCHEMA.items()})
    columns = {name: [row.get(name) for row in rows] for name in SCHEMA}
    table = pl.DataFrame(columns, schema=stored).with_columns(
        pl.col(_TIMES).cast(pl.Datetime("ns", "UTC"))
    )
    write_table(path, table, meta)


def write_table(path: Path, table: pl.DataFrame, meta: Mapping[str, object]) -> None:
    """``write`` for rows that are already in our columns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as pending:
        temporary = Path(pending.name)
    try:
        table.write_parquet(temporary, compression="zstd", metadata={_META: json.dumps(meta)})
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass
class Fetched:
    """What one section of an exchange answered."""

    rows: list[Row] = field(default_factory=list[Row])
    # Records that could not be read. Their instruments must not look delisted.
    unreadable: set[str] = field(default_factory=set[str])
    unnamed: int = 0


@dataclass
class Merged:
    added: int = 0
    changed: int = 0
    gone: int = 0
    suspicious: str = ""


def _expired(row: Row, now: int) -> bool:
    expires = row.get("expires")
    return isinstance(expires, int) and expires <= now


def _changed(old: Row, new: Row, *, record: bool, live: frozenset[str]) -> bool:
    ignored = {*HISTORY, "everything", "source", *live}
    if any(old.get(name) != new.get(name) for name in COLUMNS if name not in ignored):
        return True
    return record and not same(str(old["everything"]), str(new["everything"]))


# How long an instrument must stay away from CCXT's lists before it counts as delisted.
_CONFIRM = 3_600 * 10**9


def merge(
    rows: list[Row],
    section: str,
    fetched: Fetched,
    now: int,
    *,
    waiting: dict[str, int] | None = None,
    live: frozenset[str] = frozenset(),
) -> Merged:
    """Apply one completely fetched section to the rows, which are changed in place.

    ``waiting`` is given for lists that come through CCXT. Their records hold live
    values and may be incomplete without saying so: only a common detail makes
    history, and an instrument is delisted when it is missing from two good
    refreshes at least an hour apart. It remembers when each was first missed.
    """
    result = Merged()
    current = {
        str(row["symbol"]): row
        for row in rows
        if row["section"] == section and row["valid_to"] is None
    }
    found = {str(row["symbol"]): row for row in fetched.rows}
    for row in found.values():
        row.setdefault("market", CRYPTO)
    open_ = [s for s, r in current.items() if r["status"] not in GONE and not _expired(r, now)]
    missing = [s for s in open_ if s not in found and s not in fetched.unreadable]
    if (current if waiting is None else open_) and not found:
        result.suspicious = "The answer was empty."
    elif len(missing) > _DROP and len(missing) > _SHARE * len(open_):
        result.suspicious = f"{len(missing)} of {len(open_)} instruments are suddenly missing."
    if result.suspicious:
        return result
    for symbol, new in found.items():
        old = current.get(symbol)
        first = now if old is None else old["first_seen"]
        if waiting is not None:
            waiting.pop(f"{section}\t{symbol}", None)
        if old is not None and not _changed(old, new, record=waiting is None, live=live):
            old["last_seen"] = now
            if waiting is not None:
                # The newest record, without a history row.
                for name in ("everything", "source", *live):
                    old[name] = new[name]
            continue
        if old is None:
            result.added += 1
        else:
            old["valid_to"] = now
            result.changed += 1
        rows.append(
            new | {"valid_from": now, "valid_to": None, "first_seen": first, "last_seen": now}
        )
    if fetched.unnamed:
        # An unnamed record could be any of the missing ones.
        return result
    for symbol, old in current.items():
        if symbol in found or symbol in fetched.unreadable or old["status"] in GONE:
            continue
        status = "expired" if _expired(old, now) else "delisted"
        if waiting is not None and status == "delisted":
            key = f"{section}\t{symbol}"
            if now - waiting.setdefault(key, now) < _CONFIRM:
                continue
            del waiting[key]
        old["valid_to"] = now
        rows.append(old | {"status": status, "valid_from": now, "valid_to": None})
        result.gone += 1
    return result


def stamp(nanoseconds: int) -> str:
    return datetime.fromtimestamp(nanoseconds / 1e9, UTC).isoformat(timespec="seconds")
