"""Same answer or not: every row, never more certain than it is."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from forge.lab.programs import compare

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

TOLERANCE = compare.DEFAULT_TOLERANCE


def table(path: Path, **columns: Any) -> Path:
    pq.write_table(pa.table(columns), path)
    return path


def check(a: Path, b: Path, keys: tuple[str, ...] = ("k",), **more: Any) -> compare.Comparison:
    return compare.compare(a, b, keys=keys, names=("A", "B"), **more)


def test_same_within_and_different(tmp_path: Path) -> None:
    a = table(tmp_path / "a.parquet", k=[1, 2, 3], v=[1.0, 2.0, float("nan")])
    b = table(tmp_path / "b.parquet", k=[3, 1, 2], v=[float("nan"), 1.0, 2.0])
    result = check(a, b)
    assert (result.answer, result.headline) == ("same", "Same answer")
    assert result.tolerance == TOLERANCE and "All 3 rows" in result.reason

    near = table(tmp_path / "near.parquet", k=[1, 2, 3], v=[1.0, 2.0 + 1e-12, float("nan")])
    assert check(a, near).headline == f"Same within {TOLERANCE}"
    assert check(a, near, tolerance="0").answer == "different"

    far = table(tmp_path / "far.parquet", k=[1, 2, 4], v=[1.0, 2.5, None])
    result = check(a, far)
    assert result.answer == "different"
    assert (result.only_first, result.only_second, result.different_rows) == (1, 1, 1)
    value = next(e for e in result.examples if e.column == "v")
    assert (value.row, value.first, value.second) == ("k 2", "2.0", "2.5")


def test_exact_numbers_are_never_rounded_away(tmp_path: Path) -> None:
    kind = pa.decimal128(38, 18)
    big = 2**60
    a = table(tmp_path / "a.parquet", k=[1], v=pa.array([Decimal("1000000000000000.000001")], kind))
    b = table(tmp_path / "b.parquet", k=[1], v=pa.array([Decimal("1000000000000000.000002")], kind))
    assert check(a, b, tolerance="0").answer == "different"
    assert check(a, b).answer == "different"
    one = table(tmp_path / "one.parquet", k=[1], v=[big])
    two = table(tmp_path / "two.parquet", k=[1], v=[big + 1])
    assert check(one, two, tolerance="0").answer == "different"
    floating = table(tmp_path / "float.parquet", k=[1], v=[float(big)])
    assert check(two, floating, tolerance="0").answer == "different"
    # A float beside an exact number is never "Same answer".
    assert check(one, floating).answer == "within"


def test_one_wrong_row_in_ten_million(tmp_path: Path) -> None:
    rows = 10_000_000
    k = pa.array(range(rows), pa.int64())
    values = pa.array(range(rows), pa.int64())
    a = table(tmp_path / "a.parquet", k=k, v=values)
    wrong = pa.concat_arrays([values[:7_000_001], pa.array([-1], pa.int64()), values[7_000_002:]])
    b = table(tmp_path / "b.parquet", k=k, v=wrong)
    result = check(a, b)
    assert (result.answer, result.different_rows, result.first_rows) == ("different", 1, rows)
    assert result.examples[0].row == "k 7000001"
    assert list(tmp_path.glob(".compare-*")) == []


def test_columns_types_keys_and_empty(tmp_path: Path) -> None:
    a = table(tmp_path / "a.parquet", k=[1, 2], v=[1, 2])
    other = table(tmp_path / "other.parquet", k=[1, 2], w=[1, 2])
    result = check(a, other)
    assert result.answer == "different" and "Only A has v" in result.reason
    text = table(tmp_path / "text.parquet", k=[1, 2], v=["1", "2"])
    assert "number in A and text in B" in check(a, text).reason
    assert check(a, a, keys=("nope",)).answer == "cannot"
    assert check(a, a, keys=()).answer == "cannot"
    assert check(a, a, keys=(), by_position=True).answer == "same"
    double = table(tmp_path / "double.parquet", k=[1, 1], v=[1, 2])
    result = check(a, double)
    assert result.answer == "cannot" and "rows share the same k" in result.reason
    none = table(tmp_path / "none.parquet", k=pa.array([], pa.int64()), v=pa.array([], pa.int64()))
    result = check(none, none)
    assert result.answer == "same" and "All 0 rows" in result.reason
    empty = table(tmp_path / "null.parquet", k=[1, None], v=[None, 2])
    assert check(empty, empty).answer == "same"
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not parquet")
    assert check(a, broken).answer == "cannot"


def test_times_zones_and_nanoseconds(tmp_path: Path) -> None:
    base = 1_767_225_600 * 10**9
    zoned = pa.timestamp("ns", "UTC")
    a = table(tmp_path / "a.parquet", k=[1, 2], t=pa.array([base, base + 1], zoned))
    b = table(tmp_path / "b.parquet", k=[1, 2], t=pa.array([base, base + 2], zoned))
    assert check(a, b).answer == "different"
    naive = table(
        tmp_path / "naive.parquet", k=[1, 2], t=pa.array([base, base + 1], pa.timestamp("ns"))
    )
    assert "without a time zone" in check(a, naive).reason
    start = datetime(2026, 1, 1, tzinfo=UTC)
    hours = [start + timedelta(hours=i) for i in range(3)]
    c = table(tmp_path / "c.parquet", k=[1, 2, 3], t=hours)
    d = table(tmp_path / "d.parquet", k=[1, 2, 3], t=[h + timedelta(hours=2) for h in hours])
    result = check(c, d)
    assert "exactly 2 hours later in B" in result.clue and "may be a clue" in result.clue


def test_text_files_keep_their_digits(tmp_path: Path) -> None:
    a = tmp_path / "a.csv"
    a.write_text("k,v,t\n1,100.000000000000000001,2026-01-01 00:00:00.000000001\n")
    b = tmp_path / "b.csv"
    b.write_text("k,v,t\n1,100.000000000000000002,2026-01-01 00:00:00.000000001\n")
    assert check(a, a).answer == "same"
    assert check(a, b, tolerance="0").answer == "different"
    later = tmp_path / "later.csv"
    later.write_text("k,v,t\n1,100.000000000000000001,2026-01-01 00:00:00.000000002\n")
    assert check(a, later).answer == "different"
    j = tmp_path / "a.json"
    j.write_text('[{"k": 1, "v": 0.5}]')
    f = table(tmp_path / "f.parquet", k=[1], v=[0.5])
    assert check(j, f).answer == "within"
