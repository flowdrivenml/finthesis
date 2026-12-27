"""One Parquet file per exchange, and its history."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import polars as pl

from forge.instruments.model import COLUMNS, GONE, HISTORY, SCHEMA, Row
from forge.instruments.values import obj, same

_META = "finthesis"
# A section that loses more than this many, and more than this share, keeps its old list.
_DROP, _SHARE = 20, 0.2


def folder(data_root: Path) -> Path:
    return data_root / "instruments"


def path_of(data_root: Path, exchange: str) -> Path:
    return folder(data_root) / f"{exchange}.parquet"


def read_meta(path: Path) -> dict[str, object]:
    try:
        return obj(json.loads(pl.read_parquet_metadata(path).get(_META, "{}")))
    except (OSError, ValueError, pl.exceptions.PolarsError):
        return {}


_TIMES = [name for name, kind in COLUMNS.items() if kind == "time"]


def read_rows(path: Path) -> list[Row]:
    """Every row, with times as nanoseconds. A file that cannot be read is an error."""
    if not path.exists():
        return []
    return pl.read_parquet(path).with_columns(pl.col(_TIMES).cast(pl.Int64)).to_dicts()


def write(path: Path, rows: list[Row], meta: Mapping[str, object]) -> None:
    """Replace the file in one step."""
    stored = pl.Schema({n: pl.Int64() if n in _TIMES else t for n, t in SCHEMA.items()})
    columns = {name: [row.get(name) for row in rows] for name in SCHEMA}
    table = pl.DataFrame(columns, schema=stored).with_columns(
        pl.col(_TIMES).cast(pl.Datetime("ns", "UTC"))
    )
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


def _changed(old: Row, new: Row) -> bool:
    ignored = {*HISTORY, "everything"}
    if any(old.get(name) != new.get(name) for name in COLUMNS if name not in ignored):
        return True
    return not same(str(old["everything"]), str(new["everything"]))


def merge(rows: list[Row], section: str, fetched: Fetched, now: int) -> Merged:
    """Apply one completely fetched section to the rows, which are changed in place."""
    result = Merged()
    current = {
        str(row["symbol"]): row
        for row in rows
        if row["section"] == section and row["valid_to"] is None
    }
    found = {str(row["symbol"]): row for row in fetched.rows}
    live = [s for s, r in current.items() if r["status"] not in GONE and not _expired(r, now)]
    missing = [s for s in live if s not in found and s not in fetched.unreadable]
    if current and not found:
        result.suspicious = "The answer was empty."
    elif len(missing) > _DROP and len(missing) > _SHARE * len(live):
        result.suspicious = f"{len(missing)} of {len(live)} instruments are suddenly missing."
    if result.suspicious:
        return result
    for symbol, new in found.items():
        old = current.get(symbol)
        first = now if old is None else old["first_seen"]
        if old is not None and not _changed(old, new):
            old["last_seen"] = now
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
        old["valid_to"] = now
        status = "expired" if _expired(old, now) else "delisted"
        rows.append(old | {"status": status, "valid_from": now, "valid_to": None})
        result.gone += 1
    return result


def stamp(nanoseconds: int) -> str:
    return datetime.fromtimestamp(nanoseconds / 1e9, UTC).isoformat(timespec="seconds")
