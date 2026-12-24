"""L2 depth and crypto markets through the real Engine into Datasets."""
# pyarrow has no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false
# ruff: noqa: ASYNC240

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pyarrow.parquet as pq
import pytest

from forge.historical.added import service
from forge.shared.paths import ProjectPaths
from forge.tests.integration.historical.added.test_add_data import (
    EXPECTED,
    datasets,
    normalized,
    request,
    workspace,
)

__all__ = ["workspace"]
pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.engine]


def final_book(paths: ProjectPaths) -> tuple[dict[Decimal, Decimal], dict[Decimal, Decimal]]:
    """Replay the Datasets files the way a reader would."""
    (events_file,) = paths.datasets_dir.rglob("events.parquet")
    levels: list[dict[str, Any]] = []
    for part in sorted(events_file.parent.glob("part-*.parquet")):
        levels.extend(pq.read_table(part).to_pylist())
    book: dict[str, dict[Decimal, Decimal]] = {"bid": {}, "ask": {}}
    for event in pq.read_table(events_file).to_pylist():
        if event["event_boundary"] == 1:  # the book starts again here
            book = {"bid": {}, "ask": {}}
        start = event["canonical_row_offset"]
        for row in levels[start : start + event["canonical_row_count"]]:
            if row["quantity_base"]:
                book[row["side"]][row["price"]] = row["quantity_base"]
            else:
                book[row["side"]].pop(row["price"], None)
    return book["bid"], book["ask"]


def market(instrument_type: str, category: str, symbol: str) -> dict[str, Any]:
    return {
        "instrument": {
            "instrument_type": instrument_type,
            "market_category": category,
            "symbol": symbol,
            "base_asset": "BTC",
            "quote_asset": "USDT",
        },
        "rules": {
            "quantity_type": "base",
            "tick_size": "0.01",
            "valid_from": datetime(2023, 1, 1, tzinfo=UTC),
            "valid_to": datetime(2027, 1, 1, tzinfo=UTC),
            "provenance": "Exchange rule page.",
        },
    }


MARKETS = [
    ("binance", "perpetual", "linear", "BTCUSDT"),
    ("bybit", "perpetual", "linear", "BTCUSDT"),
    ("okx", "perpetual", "linear", "BTC-USDT-SWAP"),
    ("okx", "future", "linear", "BTC-USDT-261225"),
    ("bitget", "spot", "spot", "BTCUSDT"),
]


async def add(paths: ProjectPaths, name: str, where: tuple[str, str, str, str]) -> dict[str, Any]:
    exchange, instrument_type, category, symbol = where
    chosen = request(paths, name, **market(instrument_type, category, symbol))
    chosen = chosen.model_copy(
        update={
            "exchange": chosen.exchange.model_copy(
                update={"code": exchange, "name": exchange.title()}
            )
        }
    )
    return await service.apply(paths, chosen)


@pytest.mark.asyncio
@pytest.mark.parametrize("where", MARKETS, ids=lambda m: ".".join(m[:2]))
@pytest.mark.parametrize("name", ["depth_l2_changes.csv", "depth_l2_snapshots.jsonl"])
async def test_depth_reaches_datasets(
    workspace: ProjectPaths, name: str, where: tuple[str, str, str, str]
) -> None:
    result = await add(workspace, name, where)
    assert result["status"] == "complete", result
    assert result["layouts"][0].startswith(".".join(where[:3]) + ".depth.import-")
    assert len(await datasets(workspace)) == 1
    bids, asks = final_book(workspace)
    best_bid, best_ask = max(bids), min(asks)
    truth = EXPECTED[name]["final_book"]
    assert [best_bid, bids[best_bid]] == [Decimal(truth["best_bid"][0]), truth["best_bid"][1]]
    assert [best_ask, asks[best_ask]] == [Decimal(truth["best_ask"][0]), truth["best_ask"][1]]


@pytest.mark.asyncio
@pytest.mark.parametrize("where", MARKETS, ids=lambda m: ".".join(m[:2]))
async def test_trades_reach_datasets_on_every_identity_rule(
    workspace: ProjectPaths, where: tuple[str, str, str, str]
) -> None:
    source = workspace.root / "plain.csv"
    source.write_text(
        "time,price,size,side\n1704067200000,42000.10,0.5,buy\n1704067201000,42000.20,0.25,sell\n"
    )
    result = await add(workspace, "plain.csv", where)
    assert result["status"] == "complete", result
    assert normalized(workspace).num_rows == 2
