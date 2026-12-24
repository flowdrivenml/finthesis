"""A user's own file through the real Engine into the testing registry."""
# pyarrow has no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false
# ruff: noqa: ASYNC240

import json
import os
import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from forge.historical.added import service
from forge.historical.added.models import AddRequest
from forge.historical.engine import managed
from forge.shared.database.testing import testing_connection as db_connection
from forge.shared.database.testing import testing_dsn as db_dsn
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[5]
FIXTURES = ROOT / "forge/tests/fixtures/added"
BINARY = Path(
    os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", ROOT / "target/debug/finthesis-normalize")
)
EXPECTED = json.loads((FIXTURES / "expected.json").read_text())["mock"]["files"]
pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.engine]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ProjectPaths:
    if not BINARY.is_file():
        pytest.skip("Build finthesis-normalize first")

    def verified(paths: ProjectPaths, target: str = "normalize") -> tuple[Path, dict[str, Any]]:
        return BINARY, {}

    monkeypatch.setattr(managed, "verified", verified)
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    shutil.copytree(ROOT / "data/.config/engine", paths.engine_config_dir)
    shutil.copyfile(
        ROOT / "scripts/install/runtime/normalize.toml", paths.engine_config_dir / "normalize.toml"
    )
    return paths


def request(paths: ProjectPaths, name: str, **market: Any) -> AddRequest:
    source = paths.root / name
    if not source.is_file():
        shutil.copyfile(FIXTURES / name, source)
    inspection = service.inspect(paths, str(source))
    return AddRequest.model_validate(
        {
            "file": str(source),
            "signature": inspection["signature"],
            "answers": inspection["answers"],
            "source": {
                "provider": "My broker",
                "product": "Trade history",
                "origin": "Downloaded from the broker's website.",
            },
            "exchange": {"code": "xetra", "name": "Xetra"},
            "markets": [
                {
                    "instrument": {
                        "instrument_type": "equity",
                        "market_category": "equity",
                        "symbol": "SAP",
                        "base_asset": "SAP",
                        "quote_asset": "EUR",
                    },
                    "rules": {
                        "quantity_type": "base",
                        "tick_size": "0.01",
                        "valid_from": datetime(2024, 1, 1, tzinfo=UTC),
                        "valid_to": datetime(2025, 1, 1, tzinfo=UTC),
                        "provenance": "Exchange rule book.",
                    },
                    **market,
                }
            ],
        }
    )


def normalized(paths: ProjectPaths) -> Any:
    files = sorted(paths.datasets_dir.rglob("*.parquet"))
    return pq.read_table(files)


async def datasets(paths: ProjectPaths) -> list[tuple[Any, ...]]:
    async with db_connection(db_dsn(ROOT)) as c:
        cursor = await c.execute("SELECT * FROM historical_datasets")
        return list(await cursor.fetchall())


@pytest.mark.asyncio
async def test_stock_trades_csv_reaches_datasets(workspace: ProjectPaths) -> None:
    chosen = request(workspace, "stock_europe_decimal_comma.csv")
    original = Path(chosen.file).read_bytes()
    result = await service.apply(workspace, chosen)
    assert result["status"] == "complete", result
    assert result["layouts"][0].startswith("xetra.equity.equity.trades.import-")
    assert Path(chosen.file).read_bytes() == original
    kept = list((service.root(workspace) / result["import_id"] / "original").iterdir())
    assert [p.read_bytes() for p in kept] == [original]
    assert len(await datasets(workspace)) == 1
    table = normalized(workspace)
    truth = EXPECTED["stock_europe_decimal_comma.csv"]
    times = table["event_timestamp_ns"].to_pylist()
    assert (table.num_rows, times[0], times[-1]) == (
        truth["rows"],
        truth["first_utc_ns"],
        truth["last_utc_ns"],
    )
    assert sum(table["quantity_base"].to_pylist()) == truth["total_size"]
    assert table["side"].to_pylist().count("buy") == truth["buys"]
    assert table["price"][0].as_py() == Decimal("62.42")
    # Running the same choices again reuses every step.
    again = await service.apply(workspace, chosen)
    assert again["archive_ids"] == result["archive_ids"]
    assert len(await datasets(workspace)) == 1
    # The same layout is recognised and filled in.
    assert service.inspect(workspace, chosen.file)["remembered"]["exchange"]["code"] == "xetra"
