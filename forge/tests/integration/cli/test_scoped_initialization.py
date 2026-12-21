"""Scoped init selects native archive identities in the explicitly chosen registry."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from forge.cli.main import main
from forge.markets.models import Market
from forge.markets.providers.public import PublicProvider
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.migrations import migrate_database
from forge.shared.paths import ProjectPaths
from forge.tests.integration.metadata_fixture import BYBIT, archive

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.mark.parametrize("testing", [False, True])
def test_init_symbol_uses_selected_registry_only(
    workspace: Path,
    testing: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[str] = []

    async def pages(
        self: PublicProvider, market: Market, *, metadata: bool
    ) -> AsyncIterator[list[dict[str, object]]]:
        assert metadata
        calls.append(f"{self.exchange}.{market}")
        yield [
            {
                "symbol": base + "USDT",
                "contractType": "LinearPerpetual",
                "baseCoin": base,
                "quoteCoin": "USDT",
                "settleCoin": "USDT",
                "priceFilter": {"tickSize": "0.1"},
                "status": "Trading",
            }
            for base in ("BTC", "ETH")
        ]

    monkeypatch.setattr(PublicProvider, "pages", pages)
    paths = ProjectPaths(workspace, workspace / "data")
    dsn = database_dsn(workspace, testing=testing)
    migrate_database(dsn=dsn, testing=testing)

    async def seed() -> None:
        async with database_connection(dsn, testing=testing) as c:
            await archive(c, paths, BYBIT)
            await archive(c, paths, ("bybit", "perpetual", "linear", "instrument", "ETHUSDT"))

    asyncio.run(seed())
    for iteration in range(2):
        exit_code = main(
            [
                "--project-root",
                str(workspace),
                "--json",
                "init",
                "--missing",
                "--exchange",
                "bybit",
                "--market",
                "linear",
                "--symbol",
                "BTCUSDT",
                "--testing" if testing else "--production",
            ]
        )
        captured = capsys.readouterr()
        assert exit_code == 0, captured
        result = json.loads(captured.out)
        assert not result["rankings"]
        stage = result["stages"][-1]
        assert stage["stage"] == "historical_metadata"
        assert stage["environment"] == ("testing" if testing else "production")
        assert stage["catalogue_examined"] == 1
        assert stage["normalization_readiness"]["eligible_archives"] == 1
        assert stage["new_specifications"] == 1 - iteration
    assert calls == ["bybit.linear"]


def test_symbol_requires_a_market_pair(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project-root", str(workspace), "init", "--symbol", "BTCUSDT", "--testing"]) != 0
    captured = capsys.readouterr()
    assert "--exchange and --market" in captured.out + captured.err
