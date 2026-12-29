"""Frozen bounded selections and isolated physical/profile drafts."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from forge.historical.imports.models import (
    HistoricalSpecs,
    ImportConfig,
    ImportIdentity,
    freeze_inputs,
)


def config(root: Path) -> ImportConfig:
    return ImportConfig(
        source_key="recording",
        root=str(root),
        patterns=["*.csv"],
        data_type="trades",
        identity=ImportIdentity(
            exchange="binance", market_category="spot", instrument_type="spot", symbol="BTCUSDT"
        ),
        specifications=HistoricalSpecs(
            as_of=datetime(2026, 1, 1, tzinfo=UTC),
            base_asset="BTC",
            quote_asset="USDT",
            quantity_type="base",
        ),
    )


def test_inputs_freeze_and_pattern_bound(tmp_path: Path) -> None:
    (tmp_path / "first.csv").write_text("a,b\n1,2\n")
    frozen = freeze_inputs(config(tmp_path))
    (tmp_path / "later.csv").write_text("a,b\n3,4\n")
    assert len(frozen) == 1
    assert frozen[0].reference == "first.csv"
    with pytest.raises(Exception, match="max_files"):
        freeze_inputs(config(tmp_path).model_copy(update={"max_files": 1}))


