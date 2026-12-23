"""The private sidebar layout: stale edits, broken files, registries and followed pins."""

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.lab import editors, notebooks, projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext, build_context
from forge.studio import layout, research
from forge.studio.session import shared_directory

pytestmark = pytest.mark.integration


@pytest.mark.anyio
async def test_layout_api(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(workspace / "home"))
    paths = ProjectPaths.resolve(root=workspace)
    project = projects.initialize(paths, "one")
    editors.notebook(paths, project.id, "book", "jupyter")
    production = build_context(project_root=workspace)
    testing = build_context(project_root=workspace, testing=True)

    def kinds(response: httpx.Response) -> list[str]:
        return [pin["kind"] for pin in response.json()["pins"]]

    def client(context: ApplicationContext, registry: str) -> httpx.AsyncClient:
        app = FastAPI()
        app.include_router(layout.router(context, registry))
        app.include_router(research.router(context))
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async with client(production, "one") as real, client(testing, "two") as test:
        first = (await real.get("/layout")).json()
        assert first == {"revision": 0, "sections": None, "pins": [], "noted": False}

        sections: list[dict[str, object]] = [
            {"id": "research", "name": "Mine", "tools": ["home", "removed-tool"]}
        ]
        body: dict[str, object] = {"revision": 0, "sections": sections}
        saved = (await real.post("/layout/sections", json=body)).raise_for_status().json()
        assert saved["revision"] == 1
        # One sidebar for both, and an unknown tool is kept rather than refused.
        assert (await test.get("/layout")).json()["sections"] == sections
        with pytest.raises(FinThesisError, match="another window"):
            await real.post("/layout/sections", json=body)

        def pin(kind: str, key: str, owner: str = "") -> dict[str, object]:
            return {"kind": kind, "key": key, "project": owner, "label": key}

        book = pin("notebook", "notebooks/book.ipynb", project.id)
        for item in (book, pin("dataset", "Merged/abc"), pin("study", "s", project.id)):
            (
                await real.post("/layout/pins", json={"pin": item, "action": "pin"})
            ).raise_for_status()
        # Registry work never crosses between Production and Testing.
        assert kinds(await test.get("/layout")) == ["notebook"]
        await test.post(
            "/layout/pins", json={"pin": pin("dataset", "Merged/abc"), "action": "unpin"}
        )
        assert kinds(await real.get("/layout")) == ["notebook", "dataset", "study"]
        moved = await real.post("/layout/pins", json={"pin": book, "action": "down"})
        assert kinds(moved) == ["dataset", "notebook", "study"]

        version = notebooks.inspect(project, "book.ipynb").version
        rename = {
            "file": "book.ipynb",
            "version": version,
            "action": "rename",
            "name": "ledger",
        }
        (await real.post(f"/projects/{project.id}/notebook", json=rename)).raise_for_status()
        keys = [p["key"] for p in (await real.get("/layout")).json()["pins"]]
        assert "notebooks/ledger.ipynb" in keys and "notebooks/book.ipynb" not in keys

        (shared_directory(production) / "layout.json").write_text("not json")
        assert (await real.get("/layout")).json()["pins"] == []
        bad: dict[str, object] = {
            "revision": 0,
            "sections": [{"id": "a b", "name": "", "tools": []}],
        }
        assert (await real.post("/layout/sections", json=bad)).status_code == 422
