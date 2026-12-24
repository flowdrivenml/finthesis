"""The same invented trades in every supported wrapper and file type, and the awkward cases.

The files are generated here, so no provider data is needed. Each one is read
with exactly the answers that inspection suggests.
"""
# pyarrow has no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false

import bz2
import gzip
import io
import json
import lzma
import os
import random
import tarfile
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq
import pytest

from forge.historical.added import cleaner
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[5]
BINARY = Path(
    os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", ROOT / "target/debug/finthesis-normalize")
)
pytestmark = [pytest.mark.integration, pytest.mark.engine]

Row = tuple[int, str, str, str, str]


def trades(seed: int, count: int = 3000) -> list[Row]:
    """(milliseconds, price, size, side, id) with exact decimal text."""
    random.seed(seed)
    time, price, rows = 1_709_640_000_000, Decimal("62000.00"), []
    for index in range(count):
        time += random.randint(1, 900)
        price += Decimal(random.randint(-500, 500)) / 100
        size = Decimal(random.randint(1, 500000)) / Decimal(100000)
        rows.append(
            (time, str(price), str(size), random.choice(["buy", "sell"]), f"t{seed}-{index}")
        )
    return rows


BTC = trades(1)
ETH = trades(2, 500)
HEADER = ["timestamp", "price", "amount", "side", "trade_id"]


def delimited(rows: list[Row], separator: str = ",") -> bytes:
    lines = [separator.join(HEADER)] + [separator.join(map(str, r)) for r in rows]
    return ("\n".join(lines) + "\n").encode()


def records(rows: list[Row]) -> list[dict[str, Any]]:
    return [dict(zip(HEADER, r, strict=True)) for r in rows]


def table(rows: list[Row]) -> pa.Table:
    columns = list(zip(*rows, strict=True))
    return pa.table(
        {
            "timestamp": pa.array(columns[0], pa.int64()),
            "price": pa.array([Decimal(v) for v in columns[1]], pa.decimal128(20, 2)),
            "amount": pa.array([Decimal(v) for v in columns[2]], pa.decimal128(20, 5)),
            "side": columns[3],
            "trade_id": columns[4],
        }
    )


def parquet(rows: list[Row]) -> bytes:
    out = io.BytesIO()
    pq.write_table(table(rows), out, row_group_size=700, compression="zstd")
    return out.getvalue()


def arrow(rows: list[Row], *, stream: bool = False) -> bytes:
    out = io.BytesIO()
    value = table(rows)
    with (ipc.new_stream if stream else ipc.new_file)(out, value.schema) as writer:
        writer.write_table(value)
    return out.getvalue()


def xlsx(rows: list[Row]) -> bytes:
    def cell(column: int, line: int, value: object) -> str:
        reference = f"{'ABCDE'[column]}{line}"
        if isinstance(value, int):
            return f'<c r="{reference}"><v>{value}</v></c>'
        return f'<c r="{reference}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'

    body = "".join(
        f'<row r="{n}">' + "".join(cell(i, n, v) for i, v in enumerate(row)) + "</row>"
        for n, row in enumerate([tuple(HEADER), *rows], 1)
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", "<Types/>")
        book.writestr("xl/workbook.xml", "<workbook/>")
        book.writestr(
            "xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{body}</sheetData></worksheet>"
        )
    return out.getvalue()


def zipped(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return out.getvalue()


def tarred(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def lz4(data: bytes) -> bytes:
    return pa.compress(data, codec="lz4", asbytes=True)


def zstd(data: bytes) -> bytes:
    return pa.compress(data, codec="zstd", asbytes=True)


BOTH = {"BTCUSDT_trades.csv": delimited(BTC), "ETHUSDT_trades.csv": delimited(ETH)}
GOOD = {
    "btc.csv": lambda: delimited(BTC),
    "btc.tsv": lambda: delimited(BTC, "\t"),
    "btc.json": lambda: json.dumps(records(BTC)).encode(),
    "btc.jsonl": lambda: "".join(json.dumps(r) + "\n" for r in records(BTC)).encode(),
    "btc.parquet": lambda: parquet(BTC),
    "btc.arrow": lambda: arrow(BTC),
    "btc.arrows": lambda: arrow(BTC, stream=True),
    "btc.xlsx": lambda: xlsx(BTC),
    "btc.zip": lambda: zipped({"BTCUSDT_trades.csv": delimited(BTC)}),
    "both.tar": lambda: tarred(BOTH),
    "both.tar.gz": lambda: gzip.compress(tarred(BOTH)),
    "btc.csv.gz": lambda: gzip.compress(delimited(BTC)),
    "btc.csv.zst": lambda: zstd(delimited(BTC)),
    "btc.csv.bz2": lambda: bz2.compress(delimited(BTC)),
    "btc.csv.xz": lambda: lzma.compress(delimited(BTC)),
    "btc.csv.lz4": lambda: lz4(delimited(BTC)),
    "btc.parquet.gz": lambda: gzip.compress(parquet(BTC)),
    "layers.gz": lambda: gzip.compress(tarred({"a/BTCUSDT.csv.gz": gzip.compress(delimited(BTC))})),
}


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    if not BINARY.is_file():
        pytest.skip("Build finthesis-normalize first")
    return ProjectPaths(tmp_path, tmp_path / "data")


def run(
    paths: ProjectPaths, name: str, data: bytes, **overrides: Any
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    source = paths.root / name
    source.write_bytes(data)
    inspection = cleaner.inspect(paths, source, executable=BINARY)
    answers = {**inspection["answers"], **overrides}
    output = paths.root / f"out-{name}"
    report = cleaner.clean(paths, source, answers, output, executable=BINARY)
    assert source.read_bytes() == data
    written = {
        s["symbol"]: gzip.decompress((output / s["file"]).read_bytes()).decode().splitlines()[1:]
        for s in report["symbols"]
    }
    return report, written


def expected(rows: list[Row]) -> list[str]:
    def plain(text: str) -> str:
        return f"{Decimal(text).normalize():f}"

    return [f"{t * 1_000_000},{plain(p)},{plain(s)},{side},{i}" for t, p, s, side, i in rows]


@pytest.mark.parametrize("name", list(GOOD))
def test_every_format_gives_the_same_trades(paths: ProjectPaths, name: str) -> None:
    report, written = run(paths, name, GOOD[name]())
    assert report["skipped"] == 0
    if name.startswith("both"):
        assert written == {"BTCUSDT": expected(BTC), "ETHUSDT": expected(ETH)}
    else:
        assert list(written.values()) == [expected(BTC)]


def refusal(paths: ProjectPaths, name: str, data: bytes) -> cleaner.CleanError:
    good = paths.root / "good.csv"
    good.write_bytes(delimited(BTC[:50]))
    answers = cleaner.inspect(paths, good, executable=BINARY)["answers"]
    source = paths.root / name
    source.write_bytes(data)
    output = paths.root / "refused"
    with pytest.raises(cleaner.CleanError) as error:
        cleaner.clean(paths, source, answers, output, executable=BINARY)
    assert not output.exists()
    assert not list(paths.root.glob(".clean-*"))
    return error.value


def test_newest_first_is_sorted(paths: ProjectPaths) -> None:
    _, written = run(paths, "newest.csv", delimited(BTC[::-1]))
    assert list(written.values()) == [expected(BTC)]


def test_newest_first_larger_than_one_sort_chunk(paths: ProjectPaths) -> None:
    rows = [(1_700_000_000_000 + i, "1.5", "2", "buy", str(i)) for i in range(600_000)]
    _, written = run(paths, "big-newest.csv", delimited(rows[::-1]))
    assert list(written.values()) == [expected(rows)]


def test_two_symbols_are_never_mixed(paths: ProjectPaths) -> None:
    header = ",".join([*HEADER, "symbol"])
    mixed = sorted(
        [(*r, "BTCUSDT") for r in BTC] + [(*r, "ETHUSDT") for r in ETH], key=lambda r: r[0]
    )
    text = header + "\n" + "".join(",".join(map(str, r)) + "\n" for r in mixed)
    _, written = run(paths, "two.csv", text.encode())
    assert written == {"BTCUSDT": expected(BTC), "ETHUSDT": expected(ETH)}


def test_bad_price_names_the_line_and_value_then_can_be_skipped(paths: ProjectPaths) -> None:
    rows = list(BTC)
    rows[10] = (rows[10][0], "62O00.5", *rows[10][2:])
    error = refusal(paths, "bad.csv", delimited(rows))
    assert (error.code, error.line, error.value) == ("bad_row", 12, "62O00.5")
    report, written = run(paths, "skip.csv", delimited(rows), skip_bad_rows=True)
    assert report["skipped"] == 1
    assert report["skip_reasons"][0]["count"] == 1
    assert list(written.values()) == [expected(rows[:10] + rows[11:])]


@pytest.mark.parametrize(
    "name,data",
    [
        ("cut.csv", delimited(BTC)[:-17]),
        ("cut.csv.gz", gzip.compress(delimited(BTC))[:-40]),
        ("cut.zst", zstd(delimited(BTC))[:-40]),
        ("cut.xz", lzma.compress(delimited(BTC))[:-12]),
        ("cut.bz2", bz2.compress(delimited(BTC))[:-12]),
        ("cut.lz4", lz4(delimited(BTC))[:-4]),
        ("cut.zip", zipped({"a.csv": delimited(BTC)})[:-100]),
        ("cut.tar", tarred({"a.csv": delimited(BTC)})[:4096]),
        ("cut.parquet", parquet(BTC)[:-100]),
        ("cut.arrow", arrow(BTC)[:-100]),
        ("cut.json", json.dumps(records(BTC)).encode()[:-50]),
    ],
)
def test_a_cut_off_download_is_never_a_partial_import(
    paths: ProjectPaths, name: str, data: bytes
) -> None:
    refusal(paths, name, data)


def test_gzip_named_csv_is_read_by_content(paths: ProjectPaths) -> None:
    _, written = run(paths, "really-gzip.csv", gzip.compress(delimited(BTC)))
    assert list(written.values()) == [expected(BTC)]


def test_duplicate_ids_are_reported_and_kept(paths: ProjectPaths) -> None:
    rows = BTC[:100] + [BTC[99]] * 3 + BTC[100:]
    report, written = run(paths, "duplicates.csv", delimited(rows))
    assert report["symbols"][0]["duplicate_trade_ids"] == 3
    assert list(written.values()) == [expected(rows)]


@pytest.mark.parametrize("data", [b"", b"timestamp,price,amount,side,trade_id\n"])
def test_an_empty_file_is_refused(paths: ProjectPaths, data: bytes) -> None:
    source = paths.root / "empty.csv"
    source.write_bytes(data)
    with pytest.raises(cleaner.CleanError):
        inspection = cleaner.inspect(paths, source, executable=BINARY)
        cleaner.clean(
            paths, source, inspection["answers"], paths.root / "empty-out", executable=BINARY
        )


def test_seconds_with_decimals_keep_every_nanosecond(paths: ProjectPaths) -> None:
    text = "time,price,size\n1709649000.000000001,1,2\n1709649000.123456789,1.1,3\n"
    _, written = run(paths, "seconds.csv", text.encode())
    assert [line.split(",")[0] for line in next(iter(written.values()))] == [
        "1709649000000000001",
        "1709649000123456789",
    ]
