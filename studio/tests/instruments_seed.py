"""A saved instrument list from recorded answers: one change, and one failed exchange."""

import asyncio
from pathlib import Path

from forge.tests.unit.instruments.exchange_answers import NOW, edited, run

DAY = 86_400 * 10**9


async def seed(root: Path) -> None:
    await run(root, "binance", "bybit", "okx", "bitget", "gateio", now=NOW - 3 * DAY)

    def leverage(value: dict[str, object]) -> None:
        value["result"]["list"][0]["leverageFilter"]["maxLeverage"] = "77.00"  # type: ignore[index]

    changed = edited("bybit_linear", leverage)
    await run(
        root,
        "bybit",
        now=NOW - 2 * DAY,
        change=lambda name: changed if name == "bybit_linear" else None,
    )
    await run(root, "okx", now=NOW - DAY, change=lambda name: 500)


asyncio.run(seed(Path.home() / "empty checkout" / "data"))
