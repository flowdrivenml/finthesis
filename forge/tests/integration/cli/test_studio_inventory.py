"""Inventory browsing and review create no provider traffic."""

from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.startup.context import build_context
from forge.studio import operations

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


async def test_catalogue_review(workspace: Path) -> None:
    context = build_context(project_root=workspace, testing=True)
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/inventory/"
    ) as c:
        for path in ("markets", "rankings"):
            result = (await c.get(path)).raise_for_status().json()
            assert not result["rows"] and not result["more"]
        request = {"action": "sync", "exchange": "bybit", "market": "linear"}
        plan = (await c.post("review", json=request)).raise_for_status().json()
        assert plan["detail"] == request and "metadata" in plan["effect"]
        assert (await c.post("review", json={**request, "exchange": "other"})).status_code == 422
        for kind, text in [
            ("exchange", 'code="bybit"\nname="Bybit"'),
            (
                "instrument",
                'exchange="bybit"\ninstrument_type="perpetual"\nmarket_category="linear"\nsymbol="BTCUSDT"\nbase_asset="BTC"\nquote_asset="USDT"\nsettlement_asset="USDT"',
            ),
        ]:
            review = (
                (await c.post("review", json={"entity": kind, "declaration": text}))
                .raise_for_status()
                .json()
            )
            assert review["effect"] == (
                "Register new identity" if kind == "instrument" else "Reuse identical registration"
            )
            assert bool((await c.get(f"catalogue?entity={kind}")).json()["rows"]) == (
                kind == "exchange"
            )
            body = {"token": review["token"]}
            assert (await c.post("confirm", json=body)).raise_for_status().json()["id"] == "1"
            assert (await c.post("confirm", json=body)).status_code == 409
        row = (await c.get("markets?search=BTC")).raise_for_status().json()["rows"][0]
        assert row["symbol"] == "BTCUSDT" and "observation_id" not in row
        assert (await c.get("catalogue?entity=instrument&offset=1")).json()["rows"] == []
        evidence = await c.get("specifications?identity=bybit.perpetual.linear.BTCUSDT")
        assert evidence.raise_for_status().json()["rows"] == []
        assert (await c.get("policy?name=../other")).status_code == 422
