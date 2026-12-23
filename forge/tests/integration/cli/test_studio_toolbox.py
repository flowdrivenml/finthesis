"""Finding and opening apps, with fake programs. No real application is started."""

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context
from forge.studio import toolbox

pytestmark = pytest.mark.integration


def fake(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    program = folder / name
    program.write_text(f"#!{sys.executable}\n{body}")
    program.chmod(0o755)


@pytest.mark.anyio
async def test_open_project(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin = workspace / "bin"
    record = workspace / "opened.json"
    fake(
        bin,
        "code",
        "import json, os, sys\n"
        f"json.dump({{'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': dict(os.environ)}}, "
        f"open({str(record)!r}, 'w'))\n",
    )
    fake(bin, "cursor", "raise SystemExit(3)\n")
    monkeypatch.setenv("PATH", str(bin))
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("PYTHONPATH", "/studio-only")
    paths = ProjectPaths.resolve(root=workspace)
    project = projects.initialize(paths, "one")
    before = sorted(os.listdir(project.directory))
    app = FastAPI()
    app.include_router(toolbox.router(build_context(project_root=workspace, testing=True)))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        found = {a["id"]: a for a in (await client.get("/toolbox")).json()["apps"]}
        assert found["vscode"]["status"] == "found" and found["vscode"]["openable"]
        assert found["typst"]["status"] == "not_found" and not found["typst"]["openable"]
        assert found["marimo"]["status"] == "installed" and found["marimo"]["version"]

        plan = (await client.get(f"/toolbox/vscode/plan/{project.id}")).json()
        assert plan["folder"] == str(project.directory) and not record.exists()

        # Only a tool and a project are accepted from the browser.
        body = {"tool": "vscode", "project": project.id}
        extra = await client.post("/toolbox/open", json={**body, "command": "rm"})
        assert extra.status_code == 422
        for tool in ("../bin/code", "typst", "tmux"):
            with pytest.raises(FinThesisError):
                await client.post("/toolbox/open", json={**body, "tool": tool})
        with pytest.raises(FinThesisError, match="closed immediately"):
            await client.post("/toolbox/open", json={**body, "tool": "cursor"})

        (await client.post("/toolbox/open", json=body)).raise_for_status()
        for _ in range(100):
            if record.exists() and record.stat().st_size:
                break
            await asyncio.sleep(0.05)
        opened = json.loads(record.read_text())
        assert opened["argv"] == ["--new-window", str(project.directory)]
        assert opened["cwd"] == str(project.directory)
        assert "PYTHONPATH" not in opened["env"]
        assert opened["env"]["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)
        assert "data/tracking/testing" in opened["env"]["MLFLOW_TRACKING_URI"]
        assert sorted(os.listdir(project.directory)) == before

        monkeypatch.delenv("DISPLAY")
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        assert "desktop" in (await client.get("/toolbox")).json()["reason"]
        with pytest.raises(FinThesisError, match="desktop"):
            await client.post("/toolbox/open", json=body)
