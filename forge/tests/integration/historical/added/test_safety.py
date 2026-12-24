"""Several days, contract sizes and an import that stops half way."""
# pyarrow has no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false
# ruff: noqa: ASYNC240

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from forge.historical.added import service
from forge.shared.paths import ProjectPaths
from forge.tests.integration.historical.added.test_add_data import (
    datasets,
    normalized,
    request,
    workspace,
)

__all__ = ["workspace"]
pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.engine]

DAY = 86_400_000
FIRST = 1_704_067_200_000


def write(paths: ProjectPaths, name: str, days: int, per_day: int = 3) -> None:
    lines = ["time,price,size,side"]
    for day in range(days):
        for i in range(per_day):
            lines.append(f"{FIRST + day * DAY + i * 1000},100.{i}5,{i + 1},buy")
    (paths.root / name).write_text("\n".join(lines) + "\n")


@pytest.mark.asyncio
async def test_several_days_in_one_file(workspace: ProjectPaths) -> None:
    write(workspace, "days.csv", days=4)
    result = await service.apply(workspace, request(workspace, "days.csv"))
    assert result["status"] == "complete", result
    assert normalized(workspace).num_rows == 12


@pytest.mark.asyncio
async def test_size_in_contracts(workspace: ProjectPaths) -> None:
    write(workspace, "contracts.csv", days=1)
    chosen = request(
        workspace,
        "contracts.csv",
        instrument={
            "instrument_type": "future",
            "market_category": "linear",
            "symbol": "ESH4",
            "base_asset": "ES",
            "quote_asset": "USD",
        },
        rules={
            "quantity_type": "contracts",
            "tick_size": "0.01",
            "contract_value": "50",
            "contract_value_asset": "ES",
            "valid_from": datetime(2024, 1, 1, tzinfo=UTC),
            "valid_to": datetime(2025, 1, 1, tzinfo=UTC),
            "provenance": "Contract specification.",
        },
    )
    result = await service.apply(workspace, chosen)
    assert result["status"] == "complete", result
    table = normalized(workspace)
    assert table["quantity_contracts"].to_pylist() == [Decimal(i) for i in (1, 2, 3)]
    assert table["quantity_base"].to_pylist() == [Decimal(i) for i in (50, 100, 150)]


class Stopped(BaseException):
    """Like the process being killed: no handler in the service sees it."""


@pytest.mark.asyncio
@pytest.mark.parametrize("step", service.STEPS)
async def test_stopping_leaves_nothing_and_retry_works(workspace: ProjectPaths, step: str) -> None:
    write(workspace, "stop.csv", days=1)
    chosen = request(workspace, "stop.csv")

    def stop(current: str) -> None:
        if current == step:
            raise Stopped

    with pytest.raises(Stopped):
        await service.apply(workspace, chosen, progress=stop)
    assert await datasets(workspace) == []
    result = await service.apply(workspace, chosen)
    assert result["status"] == "complete", result
    assert len(await datasets(workspace)) == 1
