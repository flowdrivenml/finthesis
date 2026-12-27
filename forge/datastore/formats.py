"""The canonical formats of ``formats.toml``, and the one checker for them."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from typing import Any, NamedTuple, cast

from forge.shared.errors import FinThesisError

FILE = Path(__file__).with_name("formats.toml")
BATCH = 65_536
SIZES = ("size", "volume", "bid_size", "ask_size", "open_interest")
# Metadata every canonical Parquet file carries.
FORMAT, VERSION, SOURCE = "finthesis.format", "finthesis.version", "finthesis.source"


def arrow(module: str = "") -> Any:
    """PyArrow, which is optional and has no type information."""
    return import_module("pyarrow" + ("." + module if module else ""))


class CheckError(FinThesisError, ValueError):
    """A file does not follow its format."""


class Format(NamedTuple):
    name: str
    version: int
    draft: bool
    columns: dict[str, str]  # column -> type, ending in "?" when it may be empty
    values: dict[str, list[str]]


class Checked(NamedTuple):
    type: str
    version: int
    source: str
    rows: int
    start_time: int | None
    end_time: int | None
    warnings: list[str]


@lru_cache(maxsize=1)
def formats() -> dict[str, Format]:
    document = tomllib.loads(FILE.read_text("utf-8"))
    common, shared = document.pop("common"), document.pop("values")
    return {
        name: Format(
            name,
            int(spec["version"]),
            spec["status"] == "draft",
            common | spec["columns"],
            {
                key: value
                for key, value in (shared | spec.get("values", {})).items()
                if key in common | spec["columns"]
            },
        )
        for name, spec in document.items()
    }


def own(name: str, source: str, found: Any) -> Format | None:
    """A source's own type, such as ``bybit.long_short_ratio``: the common
    columns and any others of an exact type."""
    if not name.startswith(source + "."):
        return None
    common = tomllib.loads(FILE.read_text("utf-8"))["common"]
    extra: dict[str, str] = {}
    for field in found:
        if field.name in common:
            continue
        for kind in ("text", "time", "decimal", "int", "bool"):
            if _type_matches(field.type, kind):
                extra[field.name] = kind + "?"
                break
        else:
            return None
    return Format(name, 1, False, common | extra, {})


def arrow_type(kind: str) -> Any:
    pa = arrow()
    return {
        "text": pa.dictionary(pa.int32(), pa.string()),
        "time": pa.timestamp("ns", tz="UTC"),
        "decimal": pa.decimal128(38, 18),
        "int": pa.int64(),
        "bool": pa.bool_(),
    }[kind.rstrip("?")]


def schema(name: str, source: str) -> Any:
    """The Arrow schema of one format, with the metadata a file must carry."""
    pa = arrow()
    spec = formats()[name]
    return pa.schema(
        [
            pa.field(column, arrow_type(kind), nullable=kind.endswith("?"))
            for column, kind in spec.columns.items()
        ],
        metadata={FORMAT: name, VERSION: str(spec.version), SOURCE: source},
    )


def _type_matches(actual: Any, kind: str) -> bool:
    pa = arrow()
    if kind.rstrip("?") != "text":
        return actual == arrow_type(kind)
    if pa.types.is_dictionary(actual):
        actual = actual.value_type
    return pa.types.is_string(actual) or pa.types.is_large_string(actual)


def check_file(path: Path) -> Checked:
    """Check one canonical Parquet file, reading it in pieces."""
    pa, pc, pq = arrow(), arrow("compute"), arrow("parquet")

    try:
        parquet = pq.ParquetFile(path)
    except (OSError, pa.ArrowException) as error:
        raise CheckError(f"{path.name} is not a readable Parquet file.") from error
    with parquet:
        found = cast(dict[bytes, bytes], parquet.schema_arrow.metadata or {})
        metadata = {key.decode(): value.decode() for key, value in found.items()}
        name: str = metadata.get(FORMAT, "")
        source: str = metadata.get(SOURCE, "")
        spec = formats().get(name) or own(name, source, parquet.schema_arrow)
        if spec is None or not source:
            raise CheckError(f"{path.name} does not name its format and source in its metadata.")
        if metadata.get(VERSION) != str(spec.version):
            raise CheckError(f"{path.name} is not {name} version {spec.version}.")
        fields = {field.name: field.type for field in parquet.schema_arrow}
        if missing := set(spec.columns) - set(fields):
            raise CheckError(f"{path.name} lacks columns: {', '.join(sorted(missing))}.")
        if extra := set(fields) - set(spec.columns):
            raise CheckError(f"{path.name} has unknown columns: {', '.join(sorted(extra))}.")
        for column, kind in spec.columns.items():
            if not _type_matches(fields[column], kind):
                raise CheckError(f"{path.name}: {column} must be {kind.rstrip('?')}.")

        def fail(problem: str) -> None:
            raise CheckError(f"{path.name}: {problem}")

        def any_true(mask: Any) -> bool:
            return bool(pc.any(mask, skip_nulls=True).as_py())

        rows, start, end, previous = 0, None, None, None
        for batch in parquet.iter_batches(batch_size=BATCH):
            if not batch.num_rows:
                continue
            rows += batch.num_rows
            column = {
                key: (value.cast(pa.string()) if pa.types.is_dictionary(value.type) else value)
                for key, value in zip(batch.schema.names, batch.columns, strict=True)
            }
            for key, kind in spec.columns.items():
                if not kind.endswith("?") and column[key].null_count:
                    fail(f"{key} has empty values.")
                if key in spec.values:
                    allowed = pa.array(spec.values[key], pa.string())
                    present = column[key].drop_null()
                    if any_true(pc.invert(pc.is_in(present, value_set=allowed))):
                        fail(f"{key} may only be {', '.join(spec.values[key])}.")
                if key in SIZES and any_true(pc.less(column[key], 0)):
                    fail(f"{key} is negative.")
            if name == "bars":
                for other in ("open", "close", "low"):
                    if any_true(pc.less(column["high"], column[other])):
                        fail(f"a bar has high below {other}.")
            if "message_id" in column:
                for key in ("side", "price", "size"):
                    gap = pc.equal(column["kind"], "gap")
                    if any_true(pc.and_(column[key].is_null(), pc.invert(gap))):
                        fail(f"{key} is empty in a row that is not a gap.")
                ids = column["message_id"]
                first = cast(int, ids[0].as_py())
                falls = len(ids) > 1 and any_true(pc.less(ids.slice(1), ids.slice(0, len(ids) - 1)))
                if falls or (previous is not None and first < previous):
                    fail("message_id goes down.")
                previous = cast(int, ids[len(ids) - 1].as_py())
            times = pc.min_max(column["event_time"].cast(pa.int64())).as_py()
            start = times["min"] if start is None else min(start, times["min"])
            end = times["max"] if end is None else max(end, times["max"])
    warnings = [f"The {name} format is still a draft."] if spec.draft else []
    return Checked(name, spec.version, source, rows, start, end, warnings)
