"""An imported notebook's missing file is matched with a real dataset in My data."""

import json
import threading
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.datastore.store import Store
from forge.lab.projects import imported
from forge.startup.context import ApplicationContext
from forge.studio import project_import
from forge.tests.integration.test_datastore import NAME
from forge.tests.integration.test_studio_my_data import canonical, context  # noqa: F401  # pyright: ignore[reportUnusedImport]

NOTEBOOK = 'import marimo\n\napp = marimo.App()\n\n\n@app.cell\ndef _():\n    import polars as pl\n\n    t = pl.read_csv("{name}")\n    return (t,)\n\n\nif __name__ == "__main__":\n    app.run()\n'


@pytest.mark.asyncio
async def test_a_dataset_is_suggested_and_added_to_a_copy(
    context: ApplicationContext,  # noqa: F811
    tmp_path: Path,
) -> None:
    canonical(context, tmp_path)
    dataset = Store(context.paths).load(NAME, "canonical")
    wanted = dataset.markets[0].symbol + "-trades.csv"
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "study.py").write_text(NOTEBOOK.format(name=wanted))
    project = imported.create(
        context.paths,
        imported.ImportSource(path=str(folder)),
        lambda _: None,
        threading.Event(),
    )
    app = FastAPI()
    app.include_router(project_import.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        base = f"/projects/{project.id}/import/data"
        found = (await client.get(base, params={"path": "study.py"})).raise_for_status().json()
        assert found["reads"]["files"] == [{"path": wanted, "found": False}]
        assert [s["name"] for s in found["suggestions"][wanted]] == [NAME], json.dumps(found)
        added = await client.post(base, json={"path": "study.py", "name": NAME})
        copy = added.raise_for_status().json()
    source = project.directory / "source"
    assert (source / "study.py").read_text() == (folder / "study.py").read_text()
    assert f'data("{NAME}")' in (source / copy).read_text()
