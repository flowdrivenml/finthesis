"""Looking into packages: what is there, how much, and nothing that does harm."""

import gzip
import io
import json
import tarfile
import zipfile
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

from forge.datastore import packages

pa: Any = import_module("pyarrow")
pq: Any = import_module("pyarrow.parquet")

MINUTE = 60 * 10**9
START = 1_780_000_020 * 10**9  # A whole minute.


def zipped(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


def tarred(path: Path, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return path


def gz(path: Path, content: bytes) -> Path:
    path.write_bytes(gzip.compress(content))
    return path


TABLE = b"time,price\n1,10\n2,11\n3,12\n"


def test_rows_and_size_of_every_format(tmp_path: Path) -> None:
    found = packages.count(zipped(tmp_path / "a.zip", {"a.csv": TABLE}))
    assert (found.rows, found.opened, found.names, found.problem) == (3, len(TABLE), ["a.csv"], "")
    # Without a heading row, without a last line break, and with empty lines at the end.
    assert packages.count(gz(tmp_path / "b.csv.gz", b"1,10\n2,11")).rows == 2
    assert packages.count(gz(tmp_path / "c.csv.gz", b"a,b\n1,10\n\n\n\n")).rows == 1
    assert packages.count(gz(tmp_path / "e.csv.gz", b"a,b\n")).rows == 0
    lines = b'{"ts":1}\n{"ts":2}\n'
    assert packages.count(tarred(tmp_path / "d.tar.gz", {"x/d.data": lines})).rows == 2
    book = io.BytesIO()
    with zipfile.ZipFile(book, "w") as sheet:
        rows = "".join(f'<row r="{n}"><c><v>{n}</v></c></row>' for n in range(5))
        space = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        sheet.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{space}"><sheetData>{rows}</sheetData></worksheet>',
        )
    excel = zipped(tmp_path / "f.zip", {"f.xlsx": book.getvalue()})
    assert packages.count(excel).rows == 4
    assert packages.first_rows(excel, [], 2) == ([("0", "text")], [["1"], ["2"]])
    pq.write_table(pa.table({"a": [1, 2, 3]}), tmp_path / "g.parquet")
    assert packages.count(tmp_path / "g.parquet").rows == 3
    assert packages.first_rows(tmp_path / "g.parquet", [], 2)[1] == [["1"], ["2"]]


def test_a_line_break_in_quotes_is_no_new_row(tmp_path: Path) -> None:
    path = tmp_path / "own.csv"
    path.write_bytes(b'name,text\na,"one\ntwo\n\nthree"\nb,"says ""hi"""\nc,plain\n')
    assert packages.count(path).rows == 3


@pytest.mark.parametrize("chunk", [1, 2, 3, 7])
def test_where_a_file_is_cut_makes_no_difference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    monkeypatch.setattr(packages, "CHUNK", chunk)
    path = tmp_path / "own.csv"
    path.write_bytes(b'name,text\na,"one\ntwo"\n\nb,"x""\ny"\nc,plain\n\n')
    assert packages.count(path).rows == 3


@pytest.mark.parametrize(
    ("answer", "rows"),
    [
        ({"bars": {"ABC": [{"t": "x", "o": 1}, {"t": "y", "o": 2}]}}, 2),
        ({"results": [{"t": 1}], "status": "OK"}, 1),
        ({"candlesticks": [{"end_period_ts": 1}, {"end_period_ts": 2}]}, 2),
        ({"result": {"XXBTZUSD": [["1", "2", 3.5, "b", "m", "", 9]], "last": "3"}}, 1),
        ({"trades": None}, 0),
        ({"something": 1}, None),
        ([1, 2], None),
    ],
)
def test_saved_answers(tmp_path: Path, answer: object, rows: int | None) -> None:
    path = gz(tmp_path / "a.json.gz", json.dumps(answer).encode())
    found = packages.count(path)
    assert (found.rows, found.problem) == (rows, "")


def test_several_files_and_packages_in_one(tmp_path: Path) -> None:
    inner = zipped(tmp_path / "inner.zip", {"b.csv": TABLE}).read_bytes()
    path = zipped(tmp_path / "a.zip", {"a.csv": TABLE, "more/": b"", "more/inner.zip": inner})
    found = packages.count(path)
    assert (found.rows, found.files, found.opened) == (6, 2, 2 * len(TABLE))
    listed = packages.listing(path)
    assert listed.names == ["a.csv", "inner.zip"]
    for _ in range(4):
        inner = zipped(tmp_path / "deep.zip", {"deep.zip": inner}).read_bytes()
    assert "inside packages" in packages.count(tmp_path / "deep.zip").problem


def test_names_never_lead_anywhere(tmp_path: Path) -> None:
    bad = {"../../outside.csv": TABLE, "/etc/x.csv": TABLE, "c:\\win\x1b[31m.csv": TABLE}
    for path in (zipped(tmp_path / "a.zip", bad), tarred(tmp_path / "a.tar.gz", bad)):
        before = sorted(tmp_path.parent.rglob("*"))
        found = packages.count(path)
        assert found.rows == 9
        assert found.names == ["outside.csv", "x.csv", "win?[31m.csv"]
        assert packages.first_rows(path, [], 1)[1] == [["1", "10"]]
        assert sorted(tmp_path.parent.rglob("*")) == before


def test_links_in_a_tar_are_not_followed(tmp_path: Path) -> None:
    secret = tmp_path / "secret.csv"
    secret.write_bytes(TABLE)
    with tarfile.open(tmp_path / "a.tar.gz", "w:gz") as archive:
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            member = tarfile.TarInfo("link.csv")
            member.type, member.linkname = kind, str(secret)
            archive.addfile(member)
    assert packages.count(tmp_path / "a.tar.gz").problem == "It is empty."
    assert packages.first_rows(tmp_path / "a.tar.gz", [], 3) == ([], [])


def broken(tmp_path: Path) -> dict[str, Path]:
    whole = zipped(tmp_path / "whole.zip", {"a.csv": b"a,b\n" + b"1,2\n" * 5000}).read_bytes()
    made: dict[str, bytes] = {
        "cut.zip": whole[: len(whole) // 2],
        "text.zip": b"<html>Not found</html>",
        "nothing.zip": b"",
        "cut.csv.gz": gzip.compress(TABLE * 1000)[:-30],
        "text.csv.gz": b"plain",
        "text.tar.gz": gzip.compress(b"plain"),
        "text.parquet": b"PAR1",
        "text.json": b"{",
    }
    damaged = bytearray(whole)
    damaged[60] ^= 0xFF
    made["damaged.zip"] = bytes(damaged)
    for name, content in made.items():
        (tmp_path / name).write_bytes(content)
    return {name: tmp_path / name for name in made}


def test_broken_packages_are_said_to_be_broken(tmp_path: Path) -> None:
    for name, path in broken(tmp_path).items():
        found = packages.count(path)
        assert found.problem, name
        assert found.rows is None, name
        packages.listing(path)  # Never raises.
        with pytest.raises(packages.BROKEN):
            packages.first_rows(path, [], 3)
            raise ValueError  # Showing nothing is as good.


def test_an_empty_package_and_one_with_a_password(tmp_path: Path) -> None:
    path = zipped(tmp_path / "a.zip", {})
    assert packages.listing(path).problem == packages.count(path).problem == "It is empty."
    assert packages.first_rows(path, [], 3) == ([], [])
    content = bytearray(zipped(tmp_path / "b.zip", {"a.csv": TABLE}).read_bytes())
    for mark, place in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        content[content.index(mark) + place] |= 1
    (tmp_path / "b.zip").write_bytes(content)
    assert packages.count(tmp_path / "b.zip").problem == "It has a password."


def test_a_package_that_never_ends_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(packages, "FREE", 1_000_000)
    zeros = b"0" * 20_000_000
    for path in (
        zipped(tmp_path / "a.zip", {"a.csv": zeros}),
        gz(tmp_path / "a.csv.gz", zeros),
        tarred(tmp_path / "a.tar.gz", {"a.unknown": zeros}),
    ):
        assert "far too much" in packages.count(path).problem
    # Honest data packs well too, but not like that.
    rows = b"".join(b"%d,%d\n" % (n, n * 7919 % 1013) for n in range(200_000))
    assert packages.count(gz(tmp_path / "b.csv.gz", rows)).rows == 200_000


def test_too_many_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packages, "MOST", 3)
    files = {f"{n}.csv": TABLE for n in range(5)}
    for path in (zipped(tmp_path / "a.zip", files), tarred(tmp_path / "a.tar.gz", files)):
        assert "more than 3 files" in packages.count(path).problem


def test_an_inner_package_too_large_to_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(packages, "HELD", 100)
    inner = zipped(tmp_path / "inner.zip", {"b.csv": TABLE}).read_bytes()
    assert "too large" in packages.count(zipped(tmp_path / "a.zip", {"b.zip": inner})).problem


def test_counting_can_be_stopped(tmp_path: Path) -> None:
    path = gz(tmp_path / "a.csv.gz", TABLE)
    with pytest.raises(packages.Stopped):
        packages.count(path, stopped=lambda: True)


def bars(minutes: list[int], unit: int, head: bytes = b"") -> bytes:
    return head + b"".join(b"%d,1\n" % ((START + m * MINUTE) // unit) for m in minutes)


@pytest.mark.parametrize("unit", [10**9, 10**6, 10**3])
def test_missing_minutes_in_every_time_unit(tmp_path: Path, unit: int) -> None:
    span = (START, START + 10 * MINUTE - 1)
    asked: dict[str, Any] = {"time": "time", "names": ["time", "price"], "step": 60, "span": span}
    whole = gz(tmp_path / "a.csv.gz", bars(list(range(10)), unit))
    found = packages.count(whole, **asked)
    assert (found.rows, found.missing, found.gaps) == (10, 0, [])
    some = gz(tmp_path / "b.csv.gz", bars([0, 1, 4, 5, 6, 7, 8], unit, b"time,price\n"))
    found = packages.count(some, **asked)
    assert (found.rows, found.missing) == (7, 3)
    assert [((g.first - START) // MINUTE, (g.last - START) // MINUTE) for g in found.gaps] == [
        (2, 3),
        (9, 9),
    ]


def test_a_repeated_row_hides_no_gap_and_is_still_counted(tmp_path: Path) -> None:
    path = gz(tmp_path / "a.csv.gz", bars([0, 1, 1, 2], 10**6))
    span = (START, START + 4 * MINUTE - 1)
    found = packages.count(path, time="time", names=["time", "price"], step=60, span=span)
    assert (found.rows, found.missing) == (4, 1)


def test_times_that_cannot_be_read_do_not_claim_a_check(tmp_path: Path) -> None:
    path = gz(tmp_path / "a.csv.gz", b"other,price\n1,2\n")
    span = (START, START + MINUTE)
    found = packages.count(path, time="time", step=60, span=span)
    assert (found.rows, found.missing, found.problem) == (1, None, "")
