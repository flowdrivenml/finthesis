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

    from forge.studio import research
    from forge.studio.datasets import router

    root = tmp_path / "alternate checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    context = build_context(project_root=root, testing=True)
    app = FastAPI()
    app.include_router(router(context))
    app.include_router(research.router(context))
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


@pytest.mark.asyncio
async def test_review_and_confirm_once(
    client: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import json

    from forge.lab import handoff

    async with client:
        root = tmp_path / "alternate checkout"
        monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(root))
        row = (await client.post("/datasets/synthetic")).raise_for_status().json()
        detail = (await client.get("/datasets/" + row["key"])).raise_for_status().json()
        trade = next(s for s in detail["streams"] if s["kind"] == "trades")
        project = (
            (await client.post("/projects", json={"name": "liquidity"})).raise_for_status().json()
        )
        templates = (
            (await client.get(f"/projects/{project['id']}/templates")).raise_for_status().json()
        )
        request = {
            "key": row["key"],
            "stream": trade["key"],
            "start": "1793059200000000001",
            "end": "1793059200000000002",
            "project": project["id"],
            "template": templates[0]["reference"],
            "name": "flow",
        }
        endpoint = "/research/selections/"
        preview = (await client.post(endpoint + "preview", json=request)).raise_for_status().json()
        notebook = root / preview["destination"]
        assert not notebook.exists()
        assert (
            await client.post(endpoint + "preview", json=request | {"name": "../escape"})
        ).status_code == 422
        review = request | {"digest": preview["digest"]}
        assert (
            await client.post(endpoint + "confirm", json=review | {"end": None})
        ).status_code == 409
        assert not notebook.exists()
        pair = await asyncio.gather(
            *(client.post(endpoint + "confirm", json=review) for _ in range(2))
        )
        assert sorted(r.status_code for r in pair) == [200, 409]
        opened = next(r.json() for r in pair if r.status_code == 200)
        assert opened == preview and opened["notebook"] == "notebooks/flow.ipynb"
        before = notebook.read_bytes()
        assert str(root).encode() not in before
        assert (await client.post(endpoint + "confirm", json=review)).status_code == 409
        assert before == notebook.read_bytes()
        assert (await client.get("/projects")).json()[0]["notebooks"] == ["notebooks/flow.ipynb"]
        doc = json.loads(before)
        assert all(cell.get("execution_count") is None for cell in doc["cells"])
        import ast

        cell = doc["cells"][0]
        assert cell["id"] == "forge-data"
        payload = ast.literal_eval(cell["source"].split("_forge_reopen(")[1].splitlines()[0][:-1])
        reopened, groups = await handoff.reopen(payload)
        assert reopened.project.id == project["id"]
        selected = groups[0][0]
        assert (
            selected.request.start == 1793059200000000001
            and selected.request.end == 1793059200000000002
        )
        assert selected.head(5, columns=["instrument_id"]).to_dicts() == [
            {"instrument_id": 9007199254741002}
        ]


@pytest.mark.asyncio
async def test_filters_and_stale_membership(client: httpx.AsyncClient, tmp_path: Path) -> None:
    async with client:
        row = (await client.post("/datasets/synthetic")).raise_for_status().json()
        current = (await client.get("/datasets")).json()["rows"]
        assert current == [row]
        assert (await client.get("/datasets?start=5&end=4")).status_code == 422
        assert (await client.get("/datasets?kind=depth&end=1793059200000000002")).json()[
            "rows"
        ] == []
        assert (
            await client.get(
                "/datasets?kind=depth&market_category=linear&instrument_type=perpetual"
            )
        ).json()["rows"] == [row]
        url = "/datasets/" + row["key"]
        stream = (await client.get(url)).json()["streams"][0]
        import asyncio

        (manifest,) = await asyncio.to_thread(
            lambda: list(
                tmp_path.glob(
                    "alternate checkout/data/synthetic/*/datasets/merged/501/manifest.json"
                )
            )
        )
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        assert (await client.get(url)).json()["reason"]
        assert (
            await client.post("/previews/rows", json={"key": row["key"], "stream": stream["key"]})
        ).status_code == 409
