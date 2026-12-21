"""Finite recording selection and source-binding review through the real workflow API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.catalog.models import Exchange, Instrument, Specification
from forge.catalog.service import add
from forge.historical.profiles import service as profiles
from forge.shared.database.connection import database_connection, database_dsn
from forge.startup.context import build_context
from forge.studio import imports, operations
from forge.tests.integration.cli.test_replay import ROOT, install
from forge.tests.integration.cli.test_studio_operations import settled

pytestmark = [pytest.mark.integration, pytest.mark.database]
EXAMPLES = ROOT / "docs/content/examples/catalogue"


@pytest.fixture
def client(workspace: Path) -> httpx.AsyncClient:
    context = build_context(project_root=workspace, testing=True)
    inbox = workspace / ".recordings"
    inbox.mkdir()
    (inbox / "trades.csv").write_bytes((EXAMPLES / "synthetic-trades.csv").read_bytes())
    (inbox / "alias.csv").symlink_to(inbox / "trades.csv")
    (inbox / "secret.json").write_text("private")
    (inbox / "unsupported.toml").write_text("private")
    app = FastAPI()
    app.include_router(imports.router(context))
    app.include_router(operations.router(context))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _draft(client: httpx.AsyncClient) -> dict[str, Any]:
    sources = (await client.get("/imports/sources")).raise_for_status().json()
    (file,) = sources["recordings"]
    assert file["name"] == "trades.csv"
    return dict(
        name="session",
        family="import",
        kind="recording",
        files=[file["key"]],
        content="trades",
        instrument="example_exchange.equity.equity.SYN",
    )


async def _publish(client: httpx.AsyncClient, draft: dict[str, Any]) -> None:
    plan = (await client.post("/imports/review", json=draft)).raise_for_status().json()
    if draft["family"] == "registration":
        assert plan["profile_fingerprint"] and plan["specification_fingerprint"]
    request = draft | {"digest": plan["digest"]}
    assert (await client.post("/imports/save", json=request | {"name": "new"})).status_code == 409
    (await client.post("/imports/save", json=request)).raise_for_status()
    assert (await client.post("/imports/save", json=request)).status_code == 409
    recipe = (await client.get(f"/workflows/{draft['family']}/session")).raise_for_status().json()
    assert recipe["text"] == plan["text"]
    review = (
        (
            await client.post(
                "/workflows/review",
                json=dict(
                    family=draft["family"],
                    reference="session",
                    action="run",
                    version=recipe["version"],
                ),
            )
        )
        .raise_for_status()
        .json()
    )
    started = (
        (await client.post("/workflows/confirm", json={"review": review["review"]}))
        .raise_for_status()
        .json()
    )
    result = await settled(client, started["id"])
    assert result["state"] == ("registered" if draft["family"] == "registration" else "complete"), (
        str(result)
    )
    assert result["run_id"]


@pytest.mark.asyncio
async def test_import_pinned(client: httpx.AsyncClient, workspace: Path) -> None:
    async with client:
        draft = await _draft(client)
        for changes in (
            {"root": "/"},
            {"files": ["../x.csv"]},
            {"name": "../escape"},
            {"instrument": "invalid"},
        ):
            assert (await client.post("/imports/review", json=draft | changes)).status_code == 422
        assert (await client.post("/imports/review", json=draft)).status_code == 422
        draft["specifications"] = dict(
            as_of="2024-10-28T00:00:00Z", base_asset="SYN", quote_asset="USD", quantity_type="base"
        )
        file = workspace / ".recordings/trades.csv"
        plan = (await client.post("/imports/review", json=draft)).raise_for_status().json()
        file.write_bytes(file.read_bytes() + b"\n")
        assert (
            await client.post("/imports/save", json=draft | {"digest": plan["digest"]})
        ).status_code == 409
        await _publish(client, await _draft(client) | {"specifications": draft["specifications"]})


@pytest.mark.asyncio
@pytest.mark.engine
async def test_register(client: httpx.AsyncClient, workspace: Path) -> None:
    async with client:
        paths = build_context(project_root=workspace, testing=True).paths
        install(paths, "normalize")
        draft = await _draft(client)
        start = datetime(2024, 10, 28, tzinfo=UTC)
        end = start + timedelta(days=1)
        draft.update(
            family="registration",
            start=start.isoformat(),
            end=end.isoformat(),
            provider="Recorder",
            product="Synthetic sample",
            provenance="Maintained recording fixture",
        )
        assert (await client.post("/imports/review", json=draft)).status_code == 422
        async with database_connection(database_dsn(paths.root)) as connection:
            await add(connection, Exchange(code="example_exchange", name="Example"))
            await add(
                connection,
                Instrument(
                    exchange="example_exchange",
                    instrument_type="equity",
                    market_category="equity",
                    symbol="SYN",
                    base_asset="SYN",
                    quote_asset="USD",
                ),
            )
            await add(
                connection,
                Specification(
                    instrument=draft["instrument"],
                    quantity_type="base",
                    tick_size=Decimal("0.01"),
                    valid_from=start,
                    valid_to=end,
                    provenance="Synthetic test",
                ),
            )
        profile = "example_exchange.equity.equity.trades"
        await profiles.register(paths, profile, EXAMPLES / (profile + ".toml"))
        await _publish(client, draft)
