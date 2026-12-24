"""Opening apps, with fake programs. No real application is started."""

# The fake programs are local files that answer at once.
# ruff: noqa: ASYNC240, ASYNC251

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from .fakes import Machine

pytestmark = pytest.mark.integration


def recorder(record: Path) -> str:
    return (
        "import json, os, sys\n"
        "json.dump({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'env': dict(os.environ)}, "
        f"open({str(record)!r}, 'w'))\n"
    )


async def read(record: Path) -> dict[str, object]:
    for _ in range(100):
        if record.exists() and record.stat().st_size:
            break
        await asyncio.sleep(0.05)
    value = json.loads(record.read_text())
    record.unlink()
    return value


@pytest.mark.anyio
async def test_open_with_and_without_a_project(
    machine: Machine,
    client: httpx.AsyncClient,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    record = tmp_path / "opened.json"
    machine.program("code", recorder(record))
    machine.program("cursor", "raise SystemExit(3)\n")
    monkeypatch.setenv("PYTHONPATH", "/studio-only")
    project = projects.initialize(ProjectPaths.resolve(root=workspace), "one")
    before = sorted(os.listdir(project.directory))

    plan = (await client.get(f"/apps/vscode/settings?project={project.id}")).json()
    assert plan["folder"] == str(project.directory) and not record.exists()
    extra = await client.post("/apps/open", json={"tool": "vscode", "command": "rm"})
    assert extra.status_code == 422
    for tool in ("../bin/code", "typst", "marimo"):
        try:
            assert (await client.post("/apps/open", json={"tool": tool})).status_code == 422
        except FinThesisError:
            pass
    with pytest.raises(FinThesisError, match="closed immediately"):
        await client.post("/apps/open", json={"tool": "cursor", "project": project.id})

    body = {"tool": "vscode", "project": project.id}
    (await client.post("/apps/open", json=body)).raise_for_status()
    opened = await read(record)
    env = opened["env"]
    assert isinstance(env, dict)
    assert opened["argv"] == ["--new-window", str(project.directory)]
    assert opened["cwd"] == str(project.directory)
    assert "PYTHONPATH" not in env
    assert env["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)
    assert "data/tracking/testing" in env["MLFLOW_TRACKING_URI"]
    assert sorted(os.listdir(project.directory)) == before

    (await client.post("/apps/open", json={"tool": "vscode"})).raise_for_status()
    opened = await read(record)
    assert opened["argv"] == [] and opened["cwd"] == str(machine.home)

    # A terminal tool runs inside the desktop's terminal, as an argument list.
    machine.program("xdg-terminal-exec", recorder(record))
    lazygit = machine.program("lazygit")
    await client.post("/apps/refresh")
    body = {"tool": "lazygit", "project": project.id}
    (await client.post("/apps/open", json=body)).raise_for_status()
    assert (await read(record))["argv"] == ["--", str(lazygit)]

    # Another developer app is started from its desktop file.
    other = machine.program("other-ide", recorder(record))
    machine.desktop(machine.system, "other", Exec=f"{other} --fresh %F")
    await client.post("/apps/refresh")
    (await client.post("/apps/open", json={"tool": "app.other"})).raise_for_status()
    assert (await read(record))["argv"] == ["--fresh"]

    monkeypatch.delenv("DISPLAY")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert "desktop" in (await client.get("/apps")).json()["reason"]
    with pytest.raises(FinThesisError, match="desktop"):
        await client.post("/apps/open", json={"tool": "vscode"})
