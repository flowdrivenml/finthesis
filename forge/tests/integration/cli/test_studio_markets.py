"""Review-to-execution coverage for Studio catalogue and ranking actions."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.markets.models import Market
from forge.markets.providers.public import PublicProvider
from forge.shared.database.connection import database_connection, database_dsn
from forge.startup.context import build_context
from forge.studio import operations
from forge.tests.integration.metadata_fixture import archive

ROOT = Path(__file__).resolve().parents[4]

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


async def test_market_actions(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    context = build_context(project_root=workspace, testing=True)
    directory = context.paths.config_dir / "markets/rankings"
    directory.mkdir(parents=True)
    for name in ("turnover.toml", "volume.toml"):
        (directory / name).write_bytes((ROOT / "scripts/install/rankings" / name).read_bytes())
    calls: list[tuple[str, str, bool]] = []

    async def pages(
        self: PublicProvider, market: Market, *, metadata: bool
    ) -> AsyncIterator[list[dict[str, object]]]:
        calls.append((self.exchange, market, metadata))
        if self.exchange == "bybit" and market == "spot":
            yield (
                [
                    {
                        "symbol": "BTCUSDT",
                        "baseCoin": "BTC",
                        "quoteCoin": "USDT",
                        "status": "Trading",
                        "lotSizeFilter": {"basePrecision": "0.1"},
                        "priceFilter": {"tickSize": "0.01"},
                    }
                ]
                if metadata
                else [
                    {"symbol": "BTCUSDT", "lastPrice": "2", "volume24h": "8", "turnover24h": "16"}
                ]
            )
        else:
            yield []

    monkeypatch.setattr(PublicProvider, "pages", pages)
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/inventory/"
    ) as c:

        async def submit(body: dict[str, object]) -> str:
            preview = (await c.post("review", json=body)).raise_for_status().json()
            return str(preview["token"])

        async def execute(body: dict[str, object]) -> str:
            token = await submit(body)
            result = (await c.post("confirm", json={"token": token})).raise_for_status().json()
            if "operation" not in result:
                return str(result["status"])
            async with asyncio.timeout(10):
                while True:
                    status = (
                        (await c.get("../operations/" + result["operation"]))
                        .raise_for_status()
                        .json()
                    )
                    if not status["active"]:
                        assert not status["error"], status
                        return str(status["state"])
                    await asyncio.sleep(0.01)

        assert len((await c.get("status")).json()["scopes"]) == 14
        assert (await c.get("evidence")).json()["rows"] == []
        assert (
            await c.post(
                "review", json={"action": "sync", "exchange": "bitget", "market": "inverse"}
            )
        ).status_code == 422
        assert not calls
        # A current catalogue observation alone no longer creates historical evidence.
        # Scope the enrichment to a complete exchange archive in this testing workspace.
        async with database_connection(database_dsn(workspace)) as db:
            await archive(db, context.paths, ("bybit", "spot", "spot", "instrument", "BTCUSDT"))
        body: dict[str, object] = {
            "action": "ensure",
            "exchange": ["bybit", "binance"],
            "market": ["spot", "inverse"],
        }
        assert await execute(body) == "complete"
        assert len(calls) == 4
        assert (await c.get("evidence")).json()["rows"]
        assert await execute(body) == "complete"
        assert len(calls) == 4
        assert await execute({**body, "action": "refresh", "market": "spot"}) == "complete"
        assert len(calls) == 6 and not calls[-1][-1]
        assert (
            await c.get("markets?exchange=bybit&quote_asset=USDT&availability=available")
        ).json()["rows"][0]["symbol"] == "BTCUSDT"
        template = (await c.get("policies")).json()["template"]
        draft: dict[str, object] = {
            "name": "chosen",
            "version": "",
            "text": template.replace(
                "allow_partial_universe = false", "allow_partial_universe = true"
            ),
        }
        assert (await c.post("policy/validate", json=draft)).json()["comparison_currency"] == "USDT"
        assert (
            await c.post("policy/validate", json={**draft, "text": "invalid"})
        ).status_code == 422
        assert await execute(draft) == "saved"
        file = directory / "chosen.toml"
        revision = (await c.get("policy/source?name=chosen")).json()
        token = await submit({"name": "chosen", **revision})
        file.write_text(file.read_text() + "\n")
        assert (await c.post("confirm", json={"token": token})).status_code == 409
        assert await execute({"action": "build", "name": "chosen"}) == "published"
        snapshot = (await c.get("rankings")).json()["rows"][0]["id"]
        assert (await c.get("snapshot?snapshot=" + snapshot)).json()["policy_name"] == "chosen"
        assert (await c.get("rankings?snapshot=" + snapshot + "&base_asset=BTC")).json()["rows"][0][
            "exchange"
        ] == "bybit"
        delete: dict[str, object] = {"action": "delete", "selector": "chosen"}
        token = await submit(delete)
        reference = context.paths.runs_dir / "example.json"
        reference.parent.mkdir(parents=True, exist_ok=True)
        reference.write_text(json.dumps({"ranking_snapshot_id": snapshot}))
        assert (await c.post("confirm", json={"token": token})).status_code == 409
        assert (await c.post("review", json=delete)).json()["snapshots"] == {snapshot: "blocked"}
        reference.unlink()
        assert await execute(delete) == "complete"
        assert not (await c.get("rankings")).json()["rows"]
        assert await execute({"action": "init"}) == "complete"
        assert len(calls) == 34
        assert await execute({"action": "update"}) == "complete"
        assert len((await c.get("rankings")).json()["rows"]) == 4
        assert len(calls) == 48
        assert await execute({"action": "delete", "all_snapshots": True}) == "complete"
        assert (await c.get("rankings")).json()["rows"] == []
