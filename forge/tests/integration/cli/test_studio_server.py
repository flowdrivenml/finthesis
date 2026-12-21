"""Private local sign-in and client/registry boundaries."""

import re
import socket
from pathlib import Path

import httpx
import pytest

from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.startup.context import build_context

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_studio_local_session(workspace: Path, tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from forge.studio.app import create_app
    from forge.studio.session import Session

    session = Session(tmp_path, 49991)
    session.issue()
    entrance = session.entrance
    assert entrance.stat().st_mode & 0o777 == 0o600
    form = entrance.read_text()
    value = re.findall('name="access" value="([^"]+)"', form)[0]
    app = create_app(build_context(project_root=workspace, testing=True), session, browser=False)
    transport = httpx.ASGITransport(app=app)
    url = "/api/v1/context"
    async with httpx.AsyncClient(transport=transport, base_url=session.origin) as client:
        assert (await client.get(url)).status_code == 401
        result = await client.post("/_start", data={"access": value}, headers={"origin": "null"})
        assert result.status_code == 303 and "HttpOnly" in result.headers["set-cookie"]
        assert entrance.read_text() != form
        assert (await client.post("/_start", data={"access": value})).status_code == 403
        assert (await client.get(url, headers={"host": "unrelated.local"})).status_code == 400
        assert (await client.get(url, headers={"origin": "https://example.org"})).status_code == 403
        assert (await client.get(url)).json()["environment"] == "testing"
        assert (await client.get("/api/v1/unknown")).status_code == 404
        assert (await client.post("/api/v1/projects", json={})).status_code == 403
        valid = {"origin": session.origin, "x-finthesis": "studio"}
        assert (await client.post("/api/v1/projects", json={}, headers=valid)).status_code == 422
        assert (await client.get("/api/v1/datasets")).status_code == 200
        duplicate = {"name": "Liquidity"}
        endpoint = "/api/v1/projects"
        assert (await client.post(endpoint, json=duplicate, headers=valid)).status_code == 200
        denied = await client.post(endpoint, json=duplicate, headers=valid)
        assert denied.status_code == 409
        assert denied.json()["request_id"] and "unique name" in denied.json()["detail"]
        assert str(workspace) not in denied.text


async def test_resources(workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from forge.studio import server
    from forge.studio.session import private_directory

    context = build_context(project_root=workspace, testing=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "index.html").touch()
    monkeypatch.setattr(server, "ASSETS", tmp_path)
    with acquire_file_lock(private_directory(context) / "owner"):
        with pytest.raises(FinThesisError, match="already owns"):
            await server.serve(context, port=None, browser=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with pytest.raises(FinThesisError, match="Port unavailable"):
            await server.serve(context, port=sock.getsockname()[1], browser=False)
