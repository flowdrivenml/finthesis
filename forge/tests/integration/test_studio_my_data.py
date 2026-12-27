"""One list of new and old datasets, and the line added to a notebook."""

import json
import os
from collections.abc import AsyncGenerator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from forge.datastore.store import Store
from forge.lab import projects
from forge.startup.context import ApplicationContext, build_context
from forge.studio import my_data
from forge.tests.integration.inspection_fixture import starter
from forge.tests.integration.test_datastore import NAME, adapter_folder, write


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return build_context(project_root=root, testing=True)


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncGenerator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(my_data.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as value:
        yield value


def canonical(context: ApplicationContext, tmp_path: Path) -> Store:
    store = Store(context.paths)
    folder = tmp_path / "made"
    store.add(adapter_folder(folder, write(folder / "a.parquet")))
    return store


async def listed(client: httpx.AsyncClient, query: str = "") -> list[tuple[str, str, str]]:
    found = (await client.get("/my-data" + query)).raise_for_status().json()
    return [(i["origin"], i["name"], i["state"]) for i in found["items"]]


@pytest.mark.asyncio
async def test_empty_old_new_and_both(
    client: httpx.AsyncClient, context: ApplicationContext, tmp_path: Path
) -> None:
    assert await listed(client) == []
    await starter(context.paths)
    old = await listed(client)
    assert old and {origin for origin, _, _ in old} == {"old"}
    assert await listed(client, "?source=kraken") == []
    canonical(context, tmp_path)
    both = await listed(client)
    assert both == [("new", NAME, "ready"), *old]
    assert await listed(client, "?type=trades&source=binance&state=ready") == [both[0]]
    assert await listed(client, "?search=btcusdt-perp") == [both[0]]


@pytest.mark.asyncio
async def test_detail_check_and_remove(
    client: httpx.AsyncClient, context: ApplicationContext, tmp_path: Path
) -> None:
    store = canonical(context, tmp_path)
    file = tmp_path / "made/a.parquet"
    params = {"kind": "canonical", "name": NAME}
    detail = (await client.get("/my-data/dataset", params=params)).raise_for_status().json()
    assert [c["name"] for c in detail["columns"]][:3] == ["market", "event_time", "receive_time"]
    assert detail["rows"][0][4] == "buy" and detail["versions"][0]["adapter"] == "binance 0.1.0"
    stamp = file.stat().st_mtime_ns + 10**9
    os.utime(file, ns=(stamp, stamp))
    assert (await listed(client))[0][2] == "changed"
    # Only touched: a full check confirms the fingerprint and remembers the time.
    again = (await client.post("/my-data/check", json=params)).raise_for_status().json()
    assert again["item"]["state"] == "ready"
    assert (await listed(client))[0][2] == "ready"
    file.rename(tmp_path / "moved")
    assert (await listed(client))[0][2] == "missing"
    (await client.post("/my-data/remove", json=params)).raise_for_status()
    assert await listed(client) == [] and (tmp_path / "moved").is_file()
    assert store.entries() == []


@pytest.mark.asyncio
async def test_the_notebook_line(
    client: httpx.AsyncClient, context: ApplicationContext, tmp_path: Path
) -> None:
    canonical(context, tmp_path)
    projects.initialize(context.paths, "study")
    project = projects.resolve(context.paths, "study")
    projects.notebook(context.paths, project.id, "jupyter")
    marimo = project.directory / "notebooks/plain.py"
    marimo.parent.mkdir(exist_ok=True)
    marimo.write_text(
        "import marimo\n\napp = marimo.App()\n\n\n@app.cell\ndef _():\n    return\n\n\n"
        'if __name__ == "__main__":\n    app.run()\n'
    )

    async def add(notebook: str) -> dict[str, object]:
        body = {"kind": "canonical", "name": NAME, "project": project.id, "notebook": notebook}
        answer = await client.post("/my-data/notebook", json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    assert (await add("notebooks/plain.py"))["variable"] == "trades"
    assert (await add("notebooks/plain.py"))["added"] is False
    written = marimo.read_text()
    assert written.count(my_data.IMPORT) == 1 and f'trades = data("{NAME}")' in written
    compile(written, "plain.py", "exec")

    path = project.directory / "notebooks/jupyter.ipynb"
    assert (await add("notebooks/jupyter.ipynb"))["added"]
    cells = json.loads(path.read_text())["cells"]
    assert cells[-1]["source"] == f'{my_data.IMPORT}\n\ntrades = data("{NAME}")'
    refused = await client.post(
        "/my-data/notebook",
        json={
            "kind": "canonical",
            "name": NAME,
            "project": project.id,
            "notebook": "../secret.py",
        },
    )
    assert refused.status_code == 409


@pytest.mark.asyncio
async def test_two_thousand_datasets_page_without_reading_files(
    client: httpx.AsyncClient, context: ApplicationContext, tmp_path: Path
) -> None:
    store = Store(context.paths)
    path = tmp_path / "one.csv"
    path.write_text("1\n")
    first = store.add(path, name="mine/0000/trades", type="trades", origin="mine").dataset
    for number in range(1, 2000):
        name = f"mine/{number:04}/trades"
        folder = store.folder("raw", name)
        folder.mkdir(parents=True)
        (folder / "dataset.json").write_text(
            first.model_copy(update={"name": name}).model_dump_json()
        )
    assert store.rebuild() == 2000
    path.chmod(0)  # Listing must not open a data file.
    seen: list[str] = []
    cursor: str | None = "new:0"
    while cursor:
        found = (await client.get("/my-data", params={"cursor": cursor})).raise_for_status().json()
        assert len(found["items"]) <= 50
        assert all(i["state"] == "ready" for i in found["items"])
        seen += [i["name"] for i in found["items"]]
        cursor = found["cursor"]
    assert len(set(seen)) == 2000
