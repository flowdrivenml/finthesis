"""The Add data page's API: upload, inspect, add, and recover from a refusal."""

import asyncio
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("fastapi")

from forge.historical.engine import managed
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context
from forge.studio.app import API, create_app
from forge.studio.session import Session

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "forge/tests/fixtures/added"
BINARY = Path(
    os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", ROOT / "target/debug/finthesis-normalize")
)
pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.engine]


@pytest.fixture
def client(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    if not BINARY.is_file():
        pytest.skip("Build finthesis-normalize first")

    def verified(paths: ProjectPaths, target: str = "normalize") -> tuple[Path, dict[str, Any]]:
        return BINARY, {}

    monkeypatch.setattr(managed, "verified", verified)
    context = build_context(project_root=workspace, testing=True)
    shutil.copytree(ROOT / "data/.config/engine", context.paths.engine_config_dir)
    shutil.copyfile(
        ROOT / "scripts/install/runtime/normalize.toml",
        context.paths.engine_config_dir / "normalize.toml",
    )
    session = Session(1)
    app = create_app(context, session, browser=False)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin + API,
        cookies={session.cookie: session._session},  # pyright: ignore[reportPrivateUsage]
        headers={"origin": session.origin, "x-finthesis": "studio"},
    )


async def upload(client: httpx.AsyncClient, name: str, data: bytes) -> dict[str, str]:
    response = await client.post(f"/add/upload?name={name}", content=data)
    return {"upload": response.raise_for_status().json()["upload"]}


def request(inspection: dict[str, Any]) -> dict[str, Any]:
    return {
        "answers": inspection["answers"],
        "signature": inspection["signature"],
        "source": {"provider": "My broker", "product": "History", "origin": "Broker website."},
        "exchange": {"code": "xetra", "name": "Xetra"},
        "markets": [
            {
                "instrument": {
                    "instrument_type": "equity",
                    "market_category": "equity",
                    "symbol": "SAP",
                    "base_asset": "SAP",
                    "quote_asset": "EUR",
                },
                "rules": {
                    "quantity_type": "base",
                    "tick_size": "0.01",
                    "valid_from": datetime(2024, 1, 1, tzinfo=UTC).isoformat(),
                    "valid_to": datetime(2025, 1, 1, tzinfo=UTC).isoformat(),
                    "provenance": "Exchange rule book.",
                },
            }
        ],
    }


async def finished(client: httpx.AsyncClient, job: dict[str, Any]) -> dict[str, Any]:
    for _ in range(600):
        job = (await client.get(f"/add/jobs/{job['id']}")).raise_for_status().json()
        if job["status"] != "running":
            return job
        await asyncio.sleep(0.05)
    raise AssertionError(job)


@pytest.mark.asyncio
async def test_upload_inspect_fail_then_add(client: httpx.AsyncClient) -> None:
    data = (FIXTURES / "stock_europe_decimal_comma.csv").read_bytes()
    async with client:
        broken = data.replace(b"62,44", b"oops", 1)
        file = await upload(client, "trades.csv", broken)
        seen = (await client.post("/add/inspect", json={"file": file})).raise_for_status().json()
        assert seen["problem"]["code"] == "bad_row"
        assert seen["problem"]["value"] == "oops"

        failed = await finished(
            client,
            (await client.post("/add/run", json={"file": file, "request": request(seen)}))
            .raise_for_status()
            .json(),
        )
        assert (failed["status"], failed["step"]) == ("failed", "clean"), failed
        assert "oops" in failed["message"]
        assert (await client.get("/datasets?stage=Normalized")).json()["rows"] == []

        file = await upload(client, "trades.csv", data)
        seen = (await client.post("/add/inspect", json={"file": file})).raise_for_status().json()
        assert seen["measured"]["symbols"][0]["rows"] == 2000
        job = await finished(
            client,
            (await client.post("/add/run", json={"file": file, "request": request(seen)}))
            .raise_for_status()
            .json(),
        )
        assert job["status"] == "complete", job["message"]
        (key,) = job["datasets"]
        (await client.get(f"/datasets/{key}")).raise_for_status()
        known = (
            (
                await client.post(
                    "/add/market",
                    json={
                        "exchange": "xetra",
                        "instrument_type": "equity",
                        "market_category": "equity",
                        "symbol": "SAP",
                        "first_ns": seen["measured"]["symbols"][0]["first_ns"],
                        "last_ns": seen["measured"]["symbols"][0]["last_ns"],
                    },
                )
            )
            .raise_for_status()
            .json()
        )
        assert known["rules"]["tick_size"] == "0.01"


@pytest.mark.asyncio
async def test_paths_outside_allowed_folders_are_refused(client: httpx.AsyncClient) -> None:
    async with client:
        for file in (
            {"folder": "inbox", "name": "../pyproject.toml"},
            {"folder": "/etc", "name": "hostname"},
            {"upload": "0" * 24},
        ):
            response = await client.post("/add/inspect", json={"file": file})
            assert response.status_code in (409, 422), file
        response = await client.post("/add/upload?name=..%2Fx", content=b"1")
        assert response.status_code == 422
