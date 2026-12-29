"""Is it the same answer? Two result files, every row, compared with DuckDB.

Nothing is run. Both files are read whole into a temporary database on disk, so
they may be larger than memory. Rows are matched by the chosen columns, or by
position only when that was asked for. Whole numbers and decimals are compared
exactly; the tolerance is absolute and always said.
"""

from __future__ import annotations

import math
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from forge.shared.errors import FinThesisError

DEFAULT_TOLERANCE = "0.000000001"
_EXAMPLES = 10
_SHOWN = 200
_TEXT_FORMATS = (".csv", ".json")
_INTEGER = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT")
_FLOAT = ("FLOAT", "DOUBLE")

type Answer = Literal["same", "within", "different", "cannot"]


class ColumnDifference(BaseModel):
    column: str
    rows: int


class Example(BaseModel):
    # The row: its key values, or its position.
    row: str
    # "Only in …", or a column's two values.
    column: str = ""
    first: str | None = None
    second: str | None = None


class Comparison(BaseModel):
    answer: Answer
    headline: str
    reason: str = ""
    tolerance: str
    keys: list[str] = []
    by_position: bool = False
    first_rows: int | None = None
    second_rows: int | None = None
    only_first: int = 0
    only_second: int = 0
    # Rows found in both with at least one value beyond the tolerance.
    different_rows: int = 0
    columns: list[ColumnDifference] = []
    examples: list[Example] = []
    notes: list[str] = []
    # Said only when every difference fits it.
    clue: str = ""


class Columns(BaseModel):
    """What can be chosen to match rows by."""

    first: list[str]
    second: list[str]
    both: list[str]


@dataclass(frozen=True)
class _Column:
    name: str
    type: str

    @property
    def family(self) -> str:
        t = self.type
        if t in _INTEGER or t.startswith(("U", "DECIMAL")) and t != "UUID":
            return "number"
        if t in _FLOAT:
            return "number"
        if t.startswith("TIMESTAMP"):
            zoned = "TZ" in t or "TIME ZONE" in t
            return "time with a time zone" if zoned else "time without a time zone"
        if t == "VARCHAR" or t.startswith("ENUM"):
            return "text"
        return {"BOOLEAN": "true or false", "DATE": "date"}.get(t, t)

    @property
    def floating(self) -> bool:
        return self.type in _FLOAT

    @property
    def scale(self) -> int:
        if self.type.startswith("DECIMAL("):
            return int(self.type.rstrip(")").split(",")[1])
        return 0


def _cannot(reason: str, tolerance: str, **more: Any) -> Comparison:
    return Comparison(
        answer="cannot",
        headline="Cannot compare",
        reason=reason,
        tolerance=tolerance,
        **more,
    )


def check_tolerance(text: str) -> str:
    try:
        value = Decimal(text.strip() or DEFAULT_TOLERANCE)
    except ArithmeticError as error:
        raise FinThesisError("The tolerance is a number, such as 0.000000001.") from error
    if not value.is_finite() or value < 0 or value > 10**12:
        raise FinThesisError("The tolerance is a number of zero or more.")
    if value and -int(value.as_tuple().exponent) > 30:
        raise FinThesisError("The tolerance has too many decimal places.")
    return format(value, "f")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _text(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _source(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return f"read_parquet({_text(path)})"
    if suffix == ".csv":
        # No guessing of decimals or times here: a guess can drop digits.
        return (
            f"read_csv({_text(path)}, header=true, sample_size=-1, "
            "auto_type_candidates=['BOOLEAN','BIGINT','DATE','VARCHAR'])"
        )
    if suffix == ".json":
        return f"read_json_auto({_text(path)}, sample_size=-1)"
    raise FinThesisError(f"{path.name} is not a Parquet, CSV or JSON file.")


def _exact_type(connection: Any, table: str, column: str) -> str | None:
    """The type a CSV text column can take without losing a digit."""
    name = _quote(column)
    number = r"^-?\d{1,20}(\.\d{1,18})?$"
    moment = r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?"
    kinds = {
        "DECIMAL(38,18)": number,
        "TIMESTAMPTZ_NS": moment + r" ?(Z|[+-]\d{2}(:?\d{2})?)$",
        "TIMESTAMP_NS": moment + "$",
        "DOUBLE": r"^-?(\d+(\.\d*)?([eE][+-]?\d+)?|inf|nan|infinity)$",
    }
    for kind, pattern in kinds.items():
        total, fits = connection.execute(
            f"SELECT count({name}), count(*) FILTER (regexp_full_match({name}, ?, 'i') "
            f"AND try_cast({name} AS {kind}) IS NOT NULL) FROM {table}",
            [pattern],
        ).fetchone()
        if total and total == fits:
            return kind
    return None


def _load(connection: Any, table: str, path: Path) -> list[_Column]:
    connection.execute(f"CREATE TABLE {table} AS SELECT * FROM {_source(path)}")
    described = connection.execute(f"DESCRIBE {table}").fetchall()
    if path.suffix.lower() == ".csv":
        for name, type_, *_ in described:
            if type_ == "VARCHAR" and (kind := _exact_type(connection, table, name)):
                connection.execute(
                    f"ALTER TABLE {table} ALTER {_quote(name)} TYPE {kind} "
                    f"USING CAST({_quote(name)} AS {kind})"
                )
        described = connection.execute(f"DESCRIBE {table}").fetchall()
    return [_Column(name, type_) for name, type_, *_ in described]


def _difference(a: str, b: str, one: _Column, two: _Column, tolerance: str) -> tuple[str, str]:
    """SQL for "exactly equal" and "equal within the tolerance", empty values included."""
    same = f"{a} IS NOT DISTINCT FROM {b}"
    if one.family != "number" or two.family != "number":
        return same, same
    if not one.floating and not two.floating:
        places = -int(Decimal(tolerance).as_tuple().exponent)
        scale = min(30, max(one.scale, two.scale, places, 0))
        kind = f"DECIMAL(38,{scale})"
        near = f"abs({a}::{kind} - {b}::{kind}) <= '{tolerance}'::{kind}"
    else:
        near = (
            f"isfinite({a}::DOUBLE) AND isfinite({b}::DOUBLE) "
            f"AND abs({a}::DOUBLE - {b}::DOUBLE) <= {float(tolerance)!r}"
        )
        if one.floating != two.floating:
            whole, part = (a, b) if two.floating else (b, a)
            exact = one if two.floating else two
            same = f"{a}::DOUBLE IS NOT DISTINCT FROM {b}::DOUBLE"
            if not exact.type.startswith("DECIMAL"):
                # A float that is a whole number is compared as the whole number it is.
                number = f"{part}::DOUBLE"
                is_whole = f"(isfinite({number}) AND {number} = trunc({number}))"
                gap = f"abs({whole}::HUGEINT - try_cast({part} AS HUGEINT))"
                same = (
                    f"({same}) AND try_cast({part} AS HUGEINT) IS NOT DISTINCT FROM "
                    f"{whole}::HUGEINT"
                )
                near = f"CASE WHEN {is_whole} THEN {gap} <= {math.floor(Decimal(tolerance))} ELSE {near} END"
    return same, f"({same}) OR coalesce({near}, false)"


def columns(first: Path, second: Path) -> Columns:
    import duckdb

    def names(path: Path) -> list[str]:
        with duckdb.connect() as connection:
            query = f"DESCRIBE SELECT * FROM {_source(path)}"
            return [row[0] for row in connection.execute(query).fetchall()]

    try:
        a, b = names(first), names(second)
    except duckdb.Error as error:
        raise FinThesisError(f"A result could not be read: {str(error)[:300]}") from error
    return Columns(first=a, second=b, both=[name for name in a if name in b])


def compare(
    first: Path,
    second: Path,
    *,
    keys: Sequence[str] = (),
    by_position: bool = False,
    tolerance: str = DEFAULT_TOLERANCE,
    names: tuple[str, str] = ("the first", "the second"),
    workspace: Path | None = None,
) -> Comparison:
    import duckdb

    tolerance = check_tolerance(tolerance)
    if not keys and not by_position:
        return _cannot("Choose the columns that say which row is which.", tolerance)
    folder = Path(tempfile.mkdtemp(prefix=".compare-", dir=workspace))
    try:
        with duckdb.connect(str(folder / "rows.duckdb")) as connection:
            connection.execute(f"SET temp_directory = {_text(folder / 'spill')}")
            connection.execute("SET memory_limit = '2GB'")
            connection.execute("SET TimeZone = 'UTC'")
            return _compare(connection, first, second, list(keys), by_position, tolerance, names)
    except duckdb.Error as error:
        message = str(error)
        if "No space left" in message or "Out of Memory" in message:
            message = "There is not enough room to compare results this large."
        return _cannot(message[:400], tolerance, keys=list(keys), by_position=by_position)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _compare(
    connection: Any,
    first: Path,
    second: Path,
    keys: list[str],
    by_position: bool,
    tolerance: str,
    names: tuple[str, str],
) -> Comparison:
    one = _load(connection, "first_file", first)
    two = _load(connection, "second_file", second)
    left, right = {c.name: c for c in one}, {c.name: c for c in two}
    notes: list[str] = []
    basic: dict[str, Any] = {"keys": [] if by_position else keys, "by_position": by_position}
    for path, listed in ((first, one), (second, two)):
        if path.suffix.lower() in _TEXT_FORMATS:
            notes.append(f"{path.name} is text: the types of its columns were worked out.")
        if len({c.name.casefold() for c in listed}) != len(listed):
            return _cannot(f"{path.name} has two columns of one name.", tolerance, **basic)

    def count(query: str) -> int:
        return int(connection.execute(query).fetchone()[0])

    rows = count("SELECT count(*) FROM first_file"), count("SELECT count(*) FROM second_file")
    basic |= {"first_rows": rows[0], "second_rows": rows[1]}

    structure: list[str] = []
    for index, missing in enumerate(
        ([n for n in left if n not in right], [n for n in right if n not in left])
    ):
        if missing:
            structure.append(f"Only {names[index]} has {', '.join(missing)}.")
    shared = [n for n in left if n in right]
    if not shared:
        return _cannot("They have no column of the same name.", tolerance, **basic)
    if not by_position:
        if missing := [k for k in keys if k not in shared]:
            return _cannot(f"Not a column of both: {', '.join(missing)}.", tolerance, **basic)
        for key in keys:
            if left[key].family != right[key].family:
                return _cannot(
                    f"{key} is {left[key].family} in {names[0]} and {right[key].family} in "
                    f"{names[1]}, so rows cannot be matched by it.",
                    tolerance,
                    **basic,
                )
    compared: list[str] = []
    mixed: list[str] = []
    for name in shared:
        a, b = left[name], right[name]
        if a.family != b.family:
            structure.append(f"{name} is {a.family} in {names[0]} and {b.family} in {names[1]}.")
            continue
        if name not in keys or by_position:
            compared.append(name)
            if a.family == "number" and a.floating != b.floating:
                mixed.append(name)
        if a.type != b.type:
            notes.append(f"{name} is stored as {a.type} in one and {b.type} in the other.")

    matched: list[str] = [] if by_position else keys
    used: list[str] = list(dict.fromkeys([*matched, *compared]))
    for table, source in (("a", "first_file"), ("b", "second_file")):
        parts = [f"{_quote(name)} AS c{i}" for i, name in enumerate(used)]
        parts.append("row_number() OVER () AS position")
        connection.execute(f"CREATE TABLE {table} AS SELECT {', '.join(parts)} FROM {source}")
    key_places = [] if by_position else [used.index(k) for k in keys]
    if not by_position:
        listed = ", ".join(f"c{i}" for i in key_places)
        for index, table in enumerate(("a", "b")):
            repeated = connection.execute(
                f"SELECT {listed}, count(*) FROM {table} GROUP BY {listed} "
                "HAVING count(*) > 1 ORDER BY ALL LIMIT 3"
            ).fetchall()
            if repeated:
                said = "; ".join(f"{_row(keys, r[:-1])} ({r[-1]} times)" for r in repeated)
                return _cannot(
                    f"In {names[index]}, rows share the same {', '.join(keys)}: {said}. "
                    "Choose more columns.",
                    tolerance,
                    **basic,
                    notes=notes,
                )
    match = (
        "a.position = b.position"
        if by_position
        else " AND ".join(f"a.c{i} IS NOT DISTINCT FROM b.c{i}" for i in key_places)
    )
    flags: list[int] = []
    picked = ["a.position AS a_position", "b.position AS b_position"]
    for i, name in enumerate(used):
        picked.append(f"a.c{i} AS a{i}, b.c{i} AS b{i}")
        if name in compared:
            same, near = _difference(f"a.c{i}", f"b.c{i}", left[name], right[name], tolerance)
            picked.append(f"NOT ({same}) AS inexact{i}, NOT ({near}) AS differs{i}")
            flags.append(i)
    connection.execute(
        f"CREATE TABLE j AS SELECT {', '.join(picked)} FROM a FULL OUTER JOIN b ON {match}"
    )
    both = "a_position IS NOT NULL AND b_position IS NOT NULL"
    only_first = count("SELECT count(*) FROM j WHERE b_position IS NULL")
    only_second = count("SELECT count(*) FROM j WHERE a_position IS NULL")
    any_of = " OR ".join(f"differs{i}" for i in flags) or "false"
    different = count(f"SELECT count(*) FROM j WHERE {both} AND ({any_of})")
    inexact = count(
        f"SELECT count(*) FROM j WHERE {both} AND ("
        + (" OR ".join(f"inexact{i}" for i in flags) or "false")
        + ")"
    )
    per_column = [
        ColumnDifference(column=used[i], rows=n)
        for i in flags
        if (n := count(f"SELECT count(*) FROM j WHERE {both} AND differs{i}"))
    ]
    per_column.sort(key=lambda c: -c.rows)

    def key_of(prefix: str) -> str:
        if by_position:
            return f"{prefix}_position"
        return ", ".join(f"{prefix}{i}" for i in key_places)

    def label(values: Sequence[Any]) -> str:
        return f"row {values[0]}" if by_position else _row(keys, values)

    width = 1 if by_position else len(key_places)
    examples: list[Example] = []
    for total, prefix, other, name in (
        (only_first, "a", "b", names[0]),
        (only_second, "b", "a", names[1]),
    ):
        if total:
            found = connection.execute(
                f"SELECT {key_of(prefix)} FROM j WHERE {other}_position IS NULL "
                f"ORDER BY {key_of(prefix)} LIMIT {_EXAMPLES}"
            ).fetchall()
            examples += [Example(row=label(r), column=f"only in {name}") for r in found]
    for item in per_column[:5]:
        i = used.index(item.column)
        found = connection.execute(
            f"SELECT {key_of('a')}, a{i}::VARCHAR, b{i}::VARCHAR FROM j "
            f"WHERE {both} AND differs{i} ORDER BY a_position LIMIT {_EXAMPLES}"
        ).fetchall()
        examples += [
            Example(row=label(r[:width]), column=item.column, first=r[-2], second=r[-1])
            for r in found
        ]

    if mixed:
        notes.append(
            f"{', '.join(mixed)}: one side holds floating point numbers, so about 15 digits "
            "can be told apart."
        )
    json_numbers = any(p.suffix.lower() == ".json" for p in (first, second)) and any(
        left[n].family == "number" and (left[n].floating or right[n].floating) for n in compared
    )
    base: dict[str, Any] = basic | {
        "tolerance": tolerance,
        "notes": notes,
        "only_first": only_first,
        "only_second": only_second,
        "different_rows": different,
        "columns": per_column,
        "examples": examples[:40],
    }
    if only_first or only_second or different or structure:
        said = list(structure)
        if only_first:
            said.append(f"{_rows(only_first, 'is')} only in {names[0]}.")
        if only_second:
            said.append(f"{_rows(only_second, 'is')} only in {names[1]}.")
        if different:
            said.append(f"{_rows(different, 'has')} a different value.")
        clue = _clue(connection, used, left, compared, flags, both, names, by_position)
        return Comparison(
            answer="different",
            headline="Different answer",
            reason=" ".join(said),
            clue=clue if not (only_first or only_second or structure) else "",
            **base,
        )
    total = f"All {rows[0]:,} rows were compared."
    if inexact or mixed or json_numbers:
        return Comparison(
            answer="within",
            headline=f"Same within {tolerance}",
            reason=f"{total} {inexact:,} differ by no more than the tolerance.",
            **base,
        )
    return Comparison(answer="same", headline="Same answer", reason=total, **base)


def _rows(number: int, verb: str) -> str:
    plural = {"is": "are", "has": "have"}[verb]
    return f"{number:,} row {verb}" if number == 1 else f"{number:,} rows {plural}"


def _row(keys: list[str], values: Sequence[Any]) -> str:
    return ", ".join(
        f"{k} {'empty' if v is None else str(v)[:_SHOWN]}"
        for k, v in zip(keys, values, strict=True)
    )


def _clue(
    connection: Any,
    used: list[str],
    left: dict[str, _Column],
    compared: list[str],
    flags: list[int],
    both: str,
    names: tuple[str, str],
    by_position: bool,
) -> str:
    """Only what is true of every differing value."""
    for i in flags:
        name = used[i]
        family = left[name].family
        if name not in compared or not family.startswith("time"):
            continue
        shifts, offset, total = connection.execute(
            f"SELECT count(DISTINCT epoch_ns(b{i}) - epoch_ns(a{i})), "
            f"min(epoch_ns(b{i}) - epoch_ns(a{i})), count(*) FROM j WHERE {both} AND differs{i}"
        ).fetchone()
        if total > 1 and shifts == 1 and offset and not offset % (900 * 10**9):
            hours = offset / (3600 * 10**9)
            later = "later" if offset > 0 else "earlier"
            return (
                f"Every different {name} is exactly {abs(hours):g} hours {later} in {names[1]}. "
                "This may be a clue: a time zone."
            )
    for i in flags:
        name = used[i]
        if left[name].family != "number":
            continue
        low, high, total = connection.execute(
            f"SELECT min(b{i}::DOUBLE / nullif(a{i}::DOUBLE, 0)), "
            f"max(b{i}::DOUBLE / nullif(a{i}::DOUBLE, 0)), count(*) FROM j "
            f"WHERE {both} AND differs{i}"
        ).fetchone()
        if total > 1 and low is not None and math.isclose(low, high, rel_tol=1e-9):
            for factor in (1000.0, 100.0, -1.0, 0.001, 0.01):
                if math.isclose(low, factor, rel_tol=1e-9):
                    return (
                        f"Every different {name} in {names[1]} is {factor:g} times the one in "
                        f"{names[0]}. This may be a clue."
                    )
    return ""
