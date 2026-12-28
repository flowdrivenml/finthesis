"""Each file format the sources use, invented small, opened by the generated notebook."""

import gzip
import importlib.util
import io
import json
import tarfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from forge.getdata import engine, notebook
from forge.getdata.targets import DataTarget

DAY = date(2026, 3, 1)
SECOND = 1772323200  # Its first second.


def target(source: str, symbol: str = "ABCUSDT", type: str = "perpetual") -> DataTarget:
    return DataTarget.model_validate(
        {
            "source": source,
            "type": type,
            "category": "spot" if type == "spot" else "linear",
            "symbol": symbol,
            "base": "ABC",
        }
    )


def zipped(name: str, body: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(name, body)
    return out.getvalue()


def tarred(name: str, body: bytes) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        member.size = len(body)
        archive.addfile(member, io.BytesIO(body))
    return out.getvalue()


def sheet(rows: list[list[str]]) -> bytes:
    cells = "".join(
        "<row>" + "".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in row) + "</row>"
        for row in rows
    )
    xml = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{cells}</sheetData></worksheet>"
    )
    return zipped("day.xlsx", zipped("xl/worksheets/sheet1.xml", xml.encode()))


MS = SECOND * 1000
FIRST: dict[str, object] = {
    "type": "snapshot",
    "ts": MS,
    "data": {"a": [["2", "3"]], "b": [["1", "4"]]},
}
LINES = f"{json.dumps(FIRST)}\n{json.dumps({'type': 'delta', 'ts': MS + 1})}".encode()
OKX = json.dumps(
    {"action": "snapshot", "ts": str(MS), "asks": [["2", "3", "1"]], "bids": [["1", "4", "1"]]}
).encode()
BOOK = [["timestamp", "asks", "bids"], [str(SECOND), "[[2,3]]", "[[1,4]]"]]

CASES: list[tuple[DataTarget, str, str, bytes, int]] = [
    (target("binance", type="spot"), "bars-1m", "a.zip",
     zipped("a.csv", f"{MS * 1000},1,2,1,2,5,{MS},9,1,1,1,0\n".encode()), 1),
    (target("binance"), "funding", "a.zip",
     zipped("a.csv", f"calc_time,last_funding_rate\n{MS},0.1\n".encode()), 1),
    (target("binance"), "open-interest", "a.zip",
     zipped("a.csv", b"create_time,symbol\n2026-03-01 00:05:00,ABCUSDT\n2026-03-02 00:00:00,X\n"), 1),
    (target("binance"), "quotes", "a.zip",
     zipped("a.csv", f"update_id,transaction_time\n1,{MS}\n".encode()), 1),
    (target("okx", "ABC-USDT-SWAP"), "bars-1m", "a.zip",
     zipped("a.csv", f"instrument_name,open_time\nABC-USDT-SWAP,{MS}\n".encode()), 1),
    (target("bybit"), "order-book", "a.zip", zipped("a.data", LINES), 2),
    (target("okx", "ABC-USDT-SWAP"), "order-book", "a.tar.gz", tarred("a.data", OKX), 2),
    (target("bitget"), "order-book", "a.zip", sheet(BOOK), 2),
    (target("gateio", "ABC_USDT"), "order-book", "a.csv.gz",
     gzip.compress(f"{SECOND},set,1,4,9,0\n{SECOND + 1},make,1,5,10,1\n".encode()), 1),
    (target("gateio", "ABC_USDT", "spot"), "trades", "a.csv.gz",
     gzip.compress(f"{SECOND}.5,1,2,3,1\n".encode()), 1),
]  # fmt: skip


def dataset(folder: Path, name: str, body: bytes) -> Path:
    folder.mkdir(parents=True)
    (folder / name).write_bytes(body)
    start = engine.nanoseconds(engine.moment(DAY))
    file = {"path": name, "start_time": start, "end_time": start + 86_400 * 10**9 - 1}
    (folder / "dataset.json").write_text(
        json.dumps({"versions": [{"version": 1, "files": [file]}]})
    )
    return folder


def sources(root: Path) -> list[notebook.Source]:
    return [
        notebook.Source(item, dataset(root / str(number), name, body), DAY, DAY, data)
        for number, (item, data, name, body, _) in enumerate(CASES)
    ]


def check(found: dict[str, Any]) -> None:
    for number, (_, data, _, _, rows) in enumerate(CASES, 1):
        frame = found[f"{data.replace('-', '_')}_{number}"]
        assert frame.height == rows, (number, data)


def test_every_format_opens_in_jupyter(tmp_path: Path) -> None:
    cells = json.loads(notebook.content("jupyter", sources(tmp_path)))["cells"]
    names: dict[str, Any] = {}
    for cell in cells:
        exec(cell["source"], names)
    check(names)


def test_every_format_opens_in_marimo(tmp_path: Path) -> None:
    pytest.importorskip("marimo")
    file = tmp_path / "opened.py"
    file.write_text(notebook.content("marimo", sources(tmp_path)))
    spec = importlib.util.spec_from_file_location("opened", file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, found = module.app.run()
    check(found)
