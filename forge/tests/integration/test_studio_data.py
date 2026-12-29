"""Managing notebook files over HTTP."""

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

    root = tmp_path / "alternate checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    context = build_context(project_root=root, testing=True)
    app = FastAPI()
    app.include_router(research.router(context))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
@pytest.mark.parametrize(("editor", "extension"), [("marimo", ".py"), ("jupyter", ".ipynb")])
async def test_manage_files(
    client: httpx.AsyncClient, tmp_path: Path, editor: str, extension: str
) -> None:
    from forge.lab import editors, projects
    from forge.shared.errors import FinThesisError

    async with client:
        root = tmp_path / "alternate checkout"
        paths = build_context(project_root=root, testing=True).paths
        a, b = [
            (await client.post("/projects", json={"name": name, "description": "Research notes"}))
            .raise_for_status()
            .json()
            for name in ("first", "other")
        ]
        assert a["description"] == "Research notes" and a["environment"] == "standard"
        base = f"/projects/{a['id']}/notebook"
        await client.post(base + "s", json={"name": "one", "editor": editor})
        file = "one" + extension
        source = root / "research/first/notebooks" / file
        original = source.read_bytes()
        inspected = (await client.get(base, params={"file": file})).raise_for_status().json()

        def body(name: str, action: str) -> dict[str, str]:
            return {"action": action, "file": name + extension, "version": inspected["version"]}

        (
            await client.post(base, json=body("one", "duplicate") | {"name": "copy"})
        ).raise_for_status()
        assert source.read_bytes() == original
        copy = source.with_name("copy" + extension)
        assert copy.read_bytes() == original
        with (
            editors.session_lease(
                projects.resolve(paths, a["id"]), file if editor == "marimo" else None
            ),
            pytest.raises(FinThesisError, match="in use"),
        ):
            await client.post(base, json=body("one", "rename") | {"name": "next"})
        (await client.post(base, json=body("one", "rename") | {"name": "next"})).raise_for_status()
        assert not source.exists()
        moved = body("next", "move") | {"target": b["id"], "name": "moved"}
        if inspected["project_bound"]:
            with pytest.raises(FinThesisError, match="pins"):
                await client.post(base, json=moved)
        else:
            (await client.post(base, json=moved)).raise_for_status()
            assert (
                root / "research/other/notebooks" / ("moved" + extension)
            ).read_bytes() == original
        with pytest.raises(FinThesisError, match="Confirm"):
            await client.post(base, json=body("copy", "delete"))
        deletion = body("copy", "delete") | {"confirm": copy.name}
        copy.write_bytes(original + b"\n")
        with pytest.raises(FinThesisError, match="changed"):
            await client.post(base, json=deletion)
        copy.write_bytes(original)
        (await client.post(base, json=deletion)).raise_for_status()
        assert not copy.exists()
