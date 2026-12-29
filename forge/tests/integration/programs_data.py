"""An invented workspace with one project and a few invented bars, for program tests."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from forge.datastore import store
from forge.datastore.formats import schema
from forge.datastore.store import Store
from forge.lab import projects
from forge.startup.context import ApplicationContext, build_context

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

BARS = "demo/btc-usdt/bars"
MINUTE = 60 * 10**9
START = 1_767_225_600 * 10**9  # 2026-01-01


def workspace(root: Path) -> ApplicationContext:
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return build_context(project_root=root, testing=True)


def add_bars(context: ApplicationContext, name: str = BARS, rows: int = 500) -> Path:
    """Canonical one-minute bars, made up, added as an adapter's folder."""
    folder = context.paths.root / "made" / name.replace("/", "-")
    folder.mkdir(parents=True)
    wanted = schema("bars", "demo")
    values: list[dict[str, Any]] = []
    for i in range(rows):
        price = Decimal(100 + (i * 7) % 13)
        values.append(
            {
                "market": "demo/btc-usdt",
                "event_time": START + i * MINUTE,
                "receive_time": None,
                "interval": "1m",
                "open": price,
                "high": price + 2,
                "low": price - 2,
                "close": price + 1,
                "volume": Decimal(1 + i % 5),
                "volume_unit": "base",
                "trade_count": 3,
            }
        )
    columns = {f.name: pa.array([r[f.name] for r in values], f.type) for f in wanted}
    file = folder / "bars.parquet"
    pq.write_table(pa.table(columns).replace_schema_metadata(wanted.metadata), file)
    listed = [
        {
            "path": file.name,
            "fingerprint": store.fingerprint(file),
            "bytes": file.stat().st_size,
        }
    ]
    version = {
        "version": 1,
        "created_at": "2026-01-02T00:00:00Z",
        "adapter": "demo 0.1.0",
        "made_from": [{"name": name, "version": 1}],
        "files": listed,
    }
    document = {
        "finthesis": 1,
        "kind": "canonical",
        "name": name,
        "type": "bars",
        "format": "bars v1",
        "source": "demo",
        "markets": [{"id": "demo/btc-usdt", "symbol": "BTCUSDT", "instrument": "spot"}],
        "versions": [version],
    }
    (folder / "dataset.json").write_text(json.dumps(document))
    Store(context.paths, testing=True).add(folder)
    return file


def project(context: ApplicationContext, name: str = "momentum") -> projects.Project:
    return projects.initialize(context.paths, name)
