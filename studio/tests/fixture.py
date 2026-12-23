"""Start the real Studio server in the browser test's empty temporary home."""

import asyncio
import functools
import os
from contextlib import suppress
from pathlib import Path

from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    database_environment,
)
from forge.shared.database.migrations import migrate_database
from forge.startup.context import build_context
from forge.studio import server
from forge.tests.integration.inspection_fixture import starter


async def recording(root: Path, raw: Path) -> None:
    """One recording and two instruments that share a ticker."""
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "flux.csv").write_text("t,m\n1000,1\n")
    async with database_connection(database_dsn(root)) as connection:
        async with connection.transaction():
            for code, kind, market in (
                ("bybit", "perpetual", "linear"),
                ("binance", "spot", "spot"),
            ):
                await connection.execute(
                    """INSERT INTO catalog_instruments
                       (exchange_id,symbol,instrument_type,market_category)
                       SELECT id,'BTCUSDT',?,? FROM catalog_exchanges WHERE code=?""",
                    (kind, market, code),
                )


def use_assets(folder: Path) -> None:
    """Serve a build from elsewhere, leaving the checkout's installed assets alone."""
    server.ASSETS = folder
    server.create_app = functools.partial(server.create_app, assets=folder)


def run() -> None:
    if build := os.environ.get("FINTHESIS_TEST_ASSETS"):
        use_assets(Path(build))
    if not Path.home().name.startswith("finthesis-studio-"):
        raise RuntimeError("Run npm run test:browser in a temporary test home.")
    root = Path.home() / "empty checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    inbox = root / ".recordings"
    inbox.mkdir()
    for name in ("early.csv", "late.csv"):
        (inbox / name).write_text("price,size\n100.01,2\n")
    context = build_context(project_root=root, testing=True)
    migrate_database(project_root=root, testing=True)
    if os.environ.get("FINTHESIS_TEST_EMPTY") != "1":
        with database_environment(testing=True):
            asyncio.run(starter(context.paths))
    if os.environ.get("FINTHESIS_TEST_RECORDING") == "1":
        with database_environment(testing=True):
            asyncio.run(recording(root, context.paths.raw_dir))
        print("Recording: " + str(context.paths.raw_dir / "flux.csv"), flush=True)
    with suppress(KeyboardInterrupt):
        asyncio.run(server.serve(context, port=None, browser=False))


if __name__ == "__main__":
    run()
