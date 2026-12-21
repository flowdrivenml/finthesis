"""HTTP requests through real SQLite, Parquet, and reviewed notebook services."""

from pathlib import Path

import httpx
import pytest

from forge.startup.context import build_context

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.fixture
def client(tmp_path: Path) -> httpx.AsyncClient:
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from forge.studio.datasets import router

    root = tmp_path / "alternate checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    context = build_context(project_root=root, testing=True)
    app = FastAPI()
    app.include_router(router(context))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_exact_stream(client: httpx.AsyncClient) -> None:
    async with client:
        assert (await client.get("/datasets")).json() == {"rows": [], "more": False}
        row = (await client.post("/datasets/synthetic")).raise_for_status().json()
        assert row["publication"] == "1" and row["synthetic"]
        assert row == (await client.post("/datasets/synthetic")).json()
        detail = (await client.get("/datasets/" + row["key"])).raise_for_status().json()
        assert len(detail["streams"]) == 2 and detail["lineage"] and detail["partitions"]
        trade = next(s for s in detail["streams"] if s["kind"] == "trades")
        assert trade["instrument_id"] == "9007199254741002"
        request = {
            "key": row["key"],
            "stream": trade["key"],
            "start": "1793059200000000001",
            "end": "1793059200000000002",
        }
        sample = (await client.post("/previews/rows", json=request)).raise_for_status().json()
        assert not sample["limited"] and sample["schema"]
        (record,) = sample["rows"]
        assert record["event_timestamp_ns"] == request["start"]
        assert "3456.1234567890123456789012345678" in record["trade"]
        assert (await client.get("/datasets?exchange=binance&kind=depth")).json()["rows"] == []
        assert len((await client.get("/datasets?symbol=ETHUSDT&kind=trade")).json()["rows"]) == 1
        assert (
            await client.post("/previews/rows", json=request | {"stream": "0" * 64})
        ).status_code == 409
        assert (await client.post("/previews/rows", json=request | {"start": 1})).status_code == 422
        assert (
            await client.post("/previews/rows", json=request | {"action": "delete"})
        ).status_code == 422
        assert (await client.get("/datasets/summary")).is_success
