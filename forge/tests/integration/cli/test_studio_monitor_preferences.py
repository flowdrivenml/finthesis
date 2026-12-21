"""Private, bounded execution monitor preferences never carry terminal commands."""

import json
from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.studio.monitor_preferences import router
from forge.studio.session import private_directory

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

PATH = "/monitor-preferences"


def open_preferences(root: Path, testing: bool = True) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(router(build_context(project_root=root, testing=testing)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_preferences(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(workspace.parent))
    defaults = {"monitor": False, "terminal": "default", "hold": False}
    selected = {"monitor": True, "terminal": "konsole", "hold": True}
    async with open_preferences(workspace) as client:
        assert (await client.get(PATH)).json() == defaults
        for invalid in (
            {"terminal": "konsole --hold"},
            {"monitor": "yes"},
            {"hold": 1},
            {"command": "custom"},
        ):
            assert (await client.post(PATH, json=invalid)).status_code == 422
        assert (await client.post(PATH, json=selected)).json() == selected
    path = private_directory(build_context(project_root=workspace, testing=True)) / "monitor.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text()) == selected
    async with open_preferences(workspace) as reopened:
        assert (await reopened.get(PATH)).json() == selected
    async with open_preferences(workspace, testing=False) as production:
        assert (await production.get(PATH)).json() == defaults


async def test_repair(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(workspace.parent))
    path = private_directory(build_context(project_root=workspace, testing=True)) / "monitor.json"
    target = workspace / "untouched"
    target.write_text('{"monitor":true}')
    path.symlink_to(target)
    async with open_preferences(workspace) as client:
        with pytest.raises(FinThesisError, match="Cannot read"):
            await client.get(PATH)
        assert (await client.post(PATH, json={"terminal": "ghostty"})).is_success
        assert target.read_text() == '{"monitor":true}'
        assert (await client.get(PATH)).json()["monitor"] is False
        path.write_text('{"terminal":"unknown"}')
        with pytest.raises(FinThesisError, match="Cannot read"):
            await client.get(PATH)
