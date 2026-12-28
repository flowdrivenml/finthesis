"""The four notebooks run from start to end on invented data."""

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

from forge.study import notebooks


def dataset(store: Path, kind: str, rows: str) -> None:
    folder = store / "raw" / "binance" / "spot" / "btcusdt" / kind
    folder.mkdir(parents=True)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("day.csv", rows)
    (folder / "day.zip").write_bytes(packed.getvalue())
    manifest = {
        "type": kind,
        "source": "binance",
        "markets": [{"symbol": "BTCUSDT"}],
        "versions": [{"version": 1, "files": [{"path": "day.zip", "start_time": 0}]}],
    }
    (folder / "dataset.json").write_text(json.dumps(manifest))


def invented(store: Path) -> None:
    rng = np.random.default_rng(3)
    start = 1_600_000_000_000
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 800)))
    dataset(
        store,
        "bars-1d",
        "".join(
            f"{start + n * 86_400_000},1,1,1,{price:.4f},1,0,0,0,0,0,0\n"
            for n, price in enumerate(close)
        ),
    )
    price = 100 + np.cumsum(rng.normal(0, 0.01, 3000))
    dataset(
        store,
        "trades",
        "".join(
            f"{n},{value:.4f},{rng.random():.4f},1,{start + n * 500},{bool(n % 3)},True\n"
            for n, value in enumerate(price)
        ),
    )


@pytest.mark.parametrize("kind", sorted(notebooks.NOTEBOOKS))
@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_it_runs(tmp_path: Path, kind: str, editor: str) -> None:
    invented(tmp_path)
    text = notebooks.content(kind, "marimo" if editor == "marimo" else "jupyter", tmp_path)
    if editor == "marimo":
        script = text
    else:
        cells = json.loads(text)["cells"]
        script = "\n".join(c["source"] for c in cells if c["cell_type"] == "code")
    path = tmp_path / "notebook.py"
    path.write_text(script, encoding="utf-8")
    done = subprocess.run(  # noqa: S603 - our own notebook
        [sys.executable, str(path)],
        cwd=tmp_path,
        env={**os.environ, "MPLBACKEND": "Agg", "PYTHONPATH": ""},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert "__STORE__" not in text
