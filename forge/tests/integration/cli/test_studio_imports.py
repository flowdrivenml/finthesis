"""Finite recording selection and source-binding review through the real workflow API."""

import tomllib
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
from forge.studio import datasets, imports, operations
from forge.studio.operation_recipes import TEMPLATES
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
    app.include_router(datasets.router(context))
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


async def _registered(client: httpx.AsyncClient, workspace: Path) -> None:
    paths = build_context(project_root=workspace, testing=True).paths
    install(paths, "normalize")
    paths.engine_config_dir.mkdir(parents=True, exist_ok=True)
    (paths.engine_config_dir / "normalize.toml").write_bytes(
        (ROOT / "scripts/install/runtime/normalize.toml").read_bytes()
    )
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


@pytest.mark.asyncio
@pytest.mark.engine
async def test_register(client: httpx.AsyncClient, workspace: Path) -> None:
    async with client:
        await _registered(client, workspace)


@pytest.mark.engine
@pytest.mark.asyncio
async def test_exact_input_chain(client: httpx.AsyncClient, workspace: Path) -> None:
    async with client:
        await _registered(client, workspace)
        paths = build_context(project_root=workspace, testing=True).paths
        profile = "example_exchange.equity.equity.trades"
        rows = (await client.get("/datasets?stage=Raw")).raise_for_status().json()["rows"]
        assert rows
        body = {"text": TEMPLATES["normalize"], "keys": [rows[0]["key"]], "family": "normalize"}
        source = (
            (await client.post("/composer/inputs", json=body)).raise_for_status().json()["text"]
        )
        (pin,) = tomllib.loads(source)["archive_pins"]
        assert pin["profile_id"] == profile
        response = (
            (
                await client.post(
                    "/workflows/normalize/exact/save", json={"text": source, "version": ""}
                )
            )
            .raise_for_status()
            .json()
        )

        async def submit(
            action: str, ref: str, version: str = "", family: str = "normalize"
        ) -> dict[str, Any]:
            checked = (
                (
                    await client.post(
                        "/workflows/review",
                        json={
                            "family": family,
                            "action": action,
                            "version": version,
                            "reference": ref,
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            started = (
                (await client.post("/workflows/confirm", json={"review": checked["review"]}))
                .raise_for_status()
                .json()
            )
            return await settled(client, started["id"])

        assert (await submit("validate", "exact", response["version"]))["state"] == "valid"
        prepared = await submit("prepare", "exact", response["version"])
        assert prepared["state"] == "prepared", str(prepared)
        execution = await submit("execute", prepared["run_id"])
        assert execution["state"] == "complete", str(execution)
        streams = (await client.get("/datasets?stage=Normalized")).raise_for_status().json()["rows"]
        assert streams
        body = {"text": TEMPLATES["merge"], "keys": [streams[0]["key"]], "family": "merge"}
        text = (await client.post("/composer/inputs", json=body)).raise_for_status().json()["text"]
        direct = tomllib.loads(text)
        assert direct["file_subset"] and direct["publication_ids"] == [
            int(streams[0]["publication"])
        ]

        install(paths, "merge")
        (paths.engine_config_dir / "merge.toml").write_bytes(
            (ROOT / "scripts/install/runtime/publication.toml").read_bytes()
        )
        version = (
            (await client.post("/workflows/merge/bound/save", json={"text": text, "version": ""}))
            .raise_for_status()
            .json()["version"]
        )
        prepared = await submit("prepare", "bound", version, "merge")
        assert prepared["state"] == "prepared", str(prepared)
        merged = await submit("execute", prepared["run_id"], family="merge")
        assert merged["state"] == "complete", str(merged)
        outputs = (await client.get("/datasets?stage=Merged")).raise_for_status().json()["rows"]
        assert outputs
        (
            await client.post(
                "/workflows/convert/create",
                json={
                    "name": "bound",
                    "kind": "publication",
                    "reference": outputs[0]["publication"],
                    "target": "USD",
                },
            )
        ).raise_for_status()
        install(paths, "convert")
        (paths.engine_config_dir / "convert.toml").write_bytes(
            (ROOT / "scripts/install/runtime/publication.toml").read_bytes()
        )
        version = (
            (await client.get("/workflows/convert/bound")).raise_for_status().json()["version"]
        )
        prepared = await submit("prepare", "bound", version, "convert")
        # This equity recording has no historical conversion specification.
        assert prepared["state"] == "blocked"
        assert "Missing historical instrument specification" in prepared["result"]["blockers"][0]
        assert not (await client.get("/datasets?stage=Converted")).json()["rows"]
