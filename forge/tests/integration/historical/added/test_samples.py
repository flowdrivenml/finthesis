"""Every provided sample goes the whole way, or is refused for being L3."""
# pyarrow has no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false
# ruff: noqa: ASYNC240

import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from forge.historical.added import service
from forge.historical.added.models import AddRequest, symbol_for
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.tests.integration.historical.added.test_add_data import (
    EXPECTED,
    FIXTURES,
    datasets,
    workspace,
)

__all__ = ["workspace"]
pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.engine]

MARKETS = {
    "stock": ("equity", "equity"),
    "etf": ("equity", "equity"),
    "future": ("future", "linear"),
    "option": ("option", "option"),
}
SAMPLES = sorted(
    str(path.relative_to(FIXTURES))
    for path in FIXTURES.rglob("*")
    if path.is_file() and path.name != "expected.json" and "LICENSE" not in path.name
)


def kind_of(name: str) -> tuple[str, str]:
    label = name.split("/")[1] if name.startswith("real/") else name
    return next((v for k, v in MARKETS.items() if k in label), MARKETS["stock"])


def request(path: Path, name: str, inspection: dict[str, Any]) -> AddRequest:
    instrument_type, category = kind_of(name)
    return AddRequest.model_validate(
        {
            "file": str(path),
            "signature": inspection["signature"],
            "answers": inspection["answers"],
            "source": {
                "provider": "Sample",
                "product": "Sample",
                "origin": "Test fixture.",
            },
            "exchange": {"code": "sample", "name": "Sample"},
            "markets": [
                {
                    "file_symbol": found["symbol"],
                    "instrument": {
                        "instrument_type": instrument_type,
                        "market_category": category,
                        "symbol": symbol_for(found["symbol"] or "SAMPLE"),
                        "base_asset": "SAMPLE",
                        "quote_asset": "USD",
                    },
                    "rules": {
                        "quantity_type": "base",
                        "tick_size": "0.000000001",
                        "valid_from": datetime(2000, 1, 1, tzinfo=UTC),
                        "valid_to": datetime(2031, 1, 1, tzinfo=UTC),
                        "provenance": "Test.",
                    },
                }
                for found in inspection["measured"]["symbols"]
            ],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", SAMPLES)
async def test_sample(workspace: ProjectPaths, name: str) -> None:
    path = workspace.root / Path(name).name
    shutil.copyfile(FIXTURES / name, path)
    if name.rsplit("/", 1)[-1].startswith(("l3", "depth_l3")):
        with pytest.raises(FinThesisError, match="FinThesis supports trades and L2"):
            service.inspect(workspace, str(path))
        return
    inspection = service.inspect(workspace, str(path))
    if name.startswith("real/brent_ice_future/l2"):
        # Databento's Brent L2 sample holds four rows whose books are all empty.
        assert "book in this file is empty" in inspection["problem"]["message"]
        return
    chosen = request(path, name, inspection)
    result = await service.apply(workspace, chosen)
    assert result["status"] == "complete", result
    assert len(await datasets(workspace)) >= 1
    depth = inspection["answers"]["data"] == "depth"
    truth = EXPECTED.get(name, {})
    tables = [pq.read_table(part) for part in workspace.datasets_dir.rglob("part-*.parquet")]
    assert sum(t.num_rows for t in tables) > 0
    if depth:
        return
    totals = {
        t["symbol"][0].as_py(): (t.num_rows, sum(t["quantity_base"].to_pylist())) for t in tables
    }
    if "symbols" in truth:
        assert totals == {
            symbol: (want["rows"], Decimal(want["total_size"]))
            for symbol, want in truth["symbols"].items()
        }
    elif "total_size" in truth:
        assert list(totals.values()) == [(truth["rows"], Decimal(truth["total_size"]))]
