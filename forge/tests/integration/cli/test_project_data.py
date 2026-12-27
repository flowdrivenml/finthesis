"""Which data a notebook reads is found in its text, and yours is suggested."""

import subprocess
from pathlib import Path

from forge.lab.projects import imported, own_data, preview
from forge.shared.paths import ProjectPaths

from .test_project_import import (
    LINK,
    build,
    git,
    marker,  # noqa: F401  # pyright: ignore[reportUnusedImport]
    paths,  # noqa: F401  # pyright: ignore[reportUnusedImport]
    run,
)

CODE = """
import pandas as pd
import yfinance as yf
from pathlib import Path

DATA = Path("data")
trades = pd.read_csv(DATA / "BTCUSDT-trades-2024-01.csv")
trades["price"] * trades["qty"]
pl.col("timestamp")
trades.to_csv("out.csv")
pd.read_parquet("https://example.invalid/x.parquet")
%matplotlib inline
"""


def cells(source: str) -> list[preview.PreviewCell]:
    return [preview.PreviewCell(id="c", kind="code", source=source)]


def candidate(name: str, type: str, symbol: str, year: int) -> own_data.Candidate:
    start = (year - 1970) * 365 * 86400 * 10**9 + 40 * 86400 * 10**9
    return own_data.Candidate(
        name,
        type,
        ((symbol, symbol[:3], symbol[3:]),),
        start,
        start + 10**15,
        ("event_time", "price", "size"),
    )


def test_reads_columns_and_downloads() -> None:
    files, columns, downloads = own_data.reads(cells(CODE))
    assert files == ["data/BTCUSDT-trades-2024-01.csv"]
    assert sorted(columns) == ["price", "qty", "timestamp"]
    assert downloads == ["a web address", "yfinance"]
    assert own_data.reads(cells("def (")) == ([], [], [])


def test_suggestions_say_why_and_what_differs() -> None:
    mine = [
        candidate("binance/ethusdt/trades", "market.trade", "ETHUSDT", 2024),
        candidate("binance/btcusdt/trades", "market.trade", "BTCUSDT", 2024),
        candidate("binance/solusdt/book", "market.book", "SOLUSDT", 2020),
    ]
    found = own_data.suggest("data/BTCUSDT-trades-2024.csv", ["price", "qty"], mine)
    assert [s.name for s in found] == ["binance/btcusdt/trades", "binance/ethusdt/trades"]
    assert "Same market: BTCUSDT." in found[0].why
    assert "The code says qty; yours is size." in found[0].differs
    assert any("ETHUSDT" in line for line in found[1].differs)
    assert own_data.suggest("notes.csv", [], mine) == []


def test_a_copy_is_written_and_the_original_is_not(
    paths: ProjectPaths,  # noqa: F811
    marker: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    origin = build(tmp_path / "origin", marker)
    project = run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    source = project.directory / "source"
    before = (source / "nb" / "live.py").read_bytes()
    first = imported.add_copy(project, "nb/live.py", "one")
    second = imported.add_copy(project, "nb/live.py", "two")
    assert (first, second) == ("nb/live-with-my-data.py", "nb/live-with-my-data-2.py")
    assert (source / "nb" / "live.py").read_bytes() == before
    assert git(source, "status", "--porcelain") == ""
    assert subprocess.run(["git", "check-ignore", "-q", first], cwd=source).returncode == 0
