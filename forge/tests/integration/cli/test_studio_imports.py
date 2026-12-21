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
        await _rebind_recording(client, workspace, "import")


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
        await _rebind_recording(client, workspace, "registration")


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
        await _derived_approval(client, streams[0])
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
        for operation in (execution, merged):
            outcome = operation["registrations"]["publication"]
            assert outcome["registration"] == "registered"
            assert outcome["transaction"] == "committed" and outcome["receipt_persisted"]
            assert float(outcome["registration_timings_ms"]["total"]) > 0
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
        assert prepared["state"] == "generated", str(prepared)
        conversion = await submit("execute", prepared["run_id"], family="convert")
        assert conversion["state"] == "complete", str(conversion)
        indexed = (await client.get("/datasets?stage=Converted")).raise_for_status().json()["rows"]
        assert indexed and indexed[0]["output_ref"]
        await _reference_trades(client, outputs[0])
        install(paths, "merge")
        later = text.replace(f"end_ns = {direct['end_ns']}", f"end_ns = {direct['end_ns'] + 1}")
        assert later != text
        version = (
            (await client.post("/workflows/merge/next/save", json={"text": later, "version": ""}))
            .raise_for_status()
            .json()["version"]
        )
        prepared = await submit("prepare", "next", version, "merge")
        assert prepared["state"] == "prepared", str(prepared)
        merged = await submit("execute", prepared["run_id"], family="merge")
        assert merged["state"] == "complete", str(merged)
        await _rebind_publication(client, outputs[0])


async def _rebind_recording(client: httpx.AsyncClient, workspace: Path, family: str) -> None:
    url = f"/workflows/{family}/session"
    original = (await client.get(url)).raise_for_status().json()
    inbox = workspace / ".recordings"
    extra = inbox / "later.csv"
    extra.write_bytes((inbox / "trades.csv").read_bytes())

    async def key() -> str:
        items = (await client.get("/imports/sources")).raise_for_status().json()["recordings"]
        return next(str(item["key"]) for item in items if item["name"] == "later.csv")

    endpoint = "/composer/rebind"
    body: dict[str, object] = dict(
        family=family, name="session", version=original["version"], keys=[await key()]
    )
    assert (await client.post(endpoint, json=body | {"folder": "/tmp"})).status_code == 409
    assert (await client.post(endpoint, json=body | {"keys": ["alias.csv"]})).status_code == 409
    preview = (await client.post(endpoint, json=body)).raise_for_status().json()
    extra.write_bytes(extra.read_bytes() + b"\n")
    assert (
        await client.post(endpoint, json=body | {"digest": preview["digest"]})
    ).status_code == 409
    assert (await client.get(url)).json() == original
    body.update(keys=[await key()], append=True)
    preview = (await client.post(endpoint, json=body)).raise_for_status().json()
    assert (await client.post(endpoint, json=body | {"digest": "a" * 64})).status_code == 409
    (await client.post(endpoint, json=body | {"digest": preview["digest"]})).raise_for_status()
    current = (await client.get(url)).json()
    assert current["text"] == preview["text"]
    doc = tomllib.loads(current["text"])
    group = doc["inputs"][0] if family == "registration" else doc
    assert group["files"] == ["trades.csv", "later.csv"]
    assert (await client.post(endpoint, json=body)).status_code == 409
    body.update(version=current["version"], append=False)
    preview = (await client.post(endpoint, json=body)).raise_for_status().json()
    direct = {"text": preview["text"], "version": current["version"]}
    assert (await client.post(url + "/save", json=direct)).status_code == 409
    (await client.post(endpoint, json=body | {"digest": preview["digest"]})).raise_for_status()
    updated = (await client.get(url)).json()
    assert "later.csv" in updated["text"] and "trades.csv" not in updated["text"]


async def _reference_trades(client: httpx.AsyncClient, output: dict[str, Any]) -> None:
    original = (await client.get("/workflows/convert/bound")).raise_for_status().json()
    streams = (await client.get("/datasets/" + output["key"])).raise_for_status().json()["streams"]
    stream = streams[0]["stream_id"]
    body = dict(
        family="convert",
        text=original["text"],
        key=output["key"],
        target="USD",
        mode="manual",
        streams=[stream],
    )
    endpoint = "/composer/references"
    selected = (await client.post(endpoint, json=body)).raise_for_status().json()["text"]
    assert tomllib.loads(selected)["reference_stream_ids"] == [stream]
    wrong = body | {"streams": ["missing"]}
    assert (await client.post(endpoint, json=wrong)).status_code == 409
    duplicate = body | {"publication": output["publication"]}
    assert (await client.post(endpoint, json=duplicate)).status_code == 409
    automatic = body | {
        "family": "pipeline",
        "text": TEMPLATES["pipeline"],
        "publication": output["publication"],
        "mode": "automatic",
        "streams": [],
    }
    text = (await client.post(endpoint, json=automatic)).raise_for_status().json()["text"]
    assert tomllib.loads(text)["convert"]["reference_publication_id"] == int(output["publication"])


async def _rebind_publication(client: httpx.AsyncClient, initial: dict[str, Any]) -> None:
    original = (await client.get("/workflows/convert/bound")).raise_for_status().json()
    outputs = (await client.get("/datasets?stage=Merged")).raise_for_status().json()["rows"]
    second = next(item for item in outputs if item["key"] != initial["key"])
    external = dict(
        family="convert",
        text=original["text"],
        target="USD",
        mode="automatic",
        streams=[],
        publication=second["publication"],
        key=second["key"],
    )
    # A trade-only source cannot use an external publication.
    assert (await client.post("/composer/references", json=external)).status_code == 422
    body: dict[str, object] = dict(
        family="convert", name="bound", version=original["version"], keys=[second["key"]]
    )
    endpoint = "/composer/rebind"
    assert (await client.post(endpoint, json=body | {"keys": [initial["key"]]})).status_code == 409
    assert (await client.post(endpoint, json=body)).status_code == 409
    body = {**body, "replace_interval": True}
    preview = (await client.post(endpoint, json=body)).raise_for_status().json()
    assert (await client.get("/workflows/convert/bound")).json() == original
    doc = tomllib.loads(preview["text"])
    assert doc["source"]["registry_publication_id"] == int(second["publication"])
    assert doc["source"]["interval"] == doc["interval"]
    assert doc["interval"]["end_ns"] == tomllib.loads(original["text"])["interval"]["end_ns"] + 1
    assert (await client.post(endpoint, json=body | {"digest": "0" * 64})).status_code == 409
    (await client.post(endpoint, json=body | {"digest": preview["digest"]})).raise_for_status()
    assert (await client.get("/workflows/convert/bound")).json()["text"] == preview["text"]


async def _derived_approval(client: httpx.AsyncClient, normalized: dict[str, Any]) -> None:
    config = """
version=1
[interval]
start=2024-10-28T00:00:00Z
end=2024-10-29T00:00:00Z
[[requests]]
source_key="session"
exchange="example_exchange"
instrument_type="equity"
market_category="equity"
data_type="trades"
scope={kind="instrument", identifier="SYN"}
"""
    version = (
        (
            await client.post(
                "/workflows/normalize/equity/save", json={"text": config, "version": ""}
            )
        )
        .raise_for_status()
        .json()["version"]
    )
    saved = dict(name="equity", family="normalize", version=version)
    derived = (await client.post("/composer/derive", json=saved)).raise_for_status().json()["text"]
    body = dict(family="merge", text=derived, keys=[normalized["key"]], derived=True)
    approved = (await client.post("/composer/inputs", json=body)).raise_for_status().json()["text"]
    assert tomllib.loads(approved)["selection"]["publication_ids"] == [
        int(normalized["publication"])
    ]
    form = (
        (await client.post("/workflows/form", json={"text": approved, "changes": {}}))
        .raise_for_status()
        .json()
    )
    assert form["derivedSource"] == "equity" and form["approved"] == [normalized["publication"]]
    reset = (
        (await client.post("/composer/inputs", json=body | {"text": approved, "keys": []}))
        .raise_for_status()
        .json()["text"]
    )
    assert tomllib.loads(reset) == tomllib.loads(derived)
