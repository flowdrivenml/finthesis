"""Private local sign-in and client/registry boundaries."""

import asyncio
import socket
import threading
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from urllib.parse import urlsplit

import httpx
import pytest

from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.startup.context import ApplicationContext, build_context

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_studio_local_session(workspace: Path, tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from forge.studio.app import create_app
    from forge.studio.session import Session

    session = Session(49991)
    value = session.issue().split("#")[1]
    app = create_app(build_context(project_root=workspace, testing=True), session, browser=False)
    transport = httpx.ASGITransport(app=app)
    url = "/api/v1/context"
    async with httpx.AsyncClient(transport=transport, base_url=session.origin) as client:
        assert (await client.get(url)).status_code == 401
        page = await client.get("/_start")
        assert "history.replaceState" in page.text and value not in page.text
        assert "no-store" in page.headers["cache-control"]
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert not (tmp_path / "open.html").exists()
        for origin in ("null", "https://example.com", ""):
            rejected = await client.post(
                "/_start", data={"access": value}, headers={"origin": origin}
            )
            assert rejected.status_code == 403
        headers = {"origin": session.origin}
        result = await client.post("/_start", data={"access": value}, headers=headers)
        assert result.status_code == 204 and "HttpOnly" in result.headers["set-cookie"]
        assert "SameSite=strict" in result.headers["set-cookie"]
        assert (
            await client.post("/_start", data={"access": value}, headers=headers)
        ).status_code == 403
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
        with pytest.raises(FinThesisError, match="Studio is starting"):
            await server.serve(context, port=None, browser=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with pytest.raises(FinThesisError, match="Port unavailable"):
            await server.serve(context, port=sock.getsockname()[1], browser=False)


async def test_ticket_expiry_and_desktop_fallback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("fastapi")
    from unittest.mock import patch

    from forge.studio import session

    monkeypatch.setenv("DISPLAY", ":test")
    owner = session.Session(49991)
    url = owner.issue()
    with patch("webbrowser.open", return_value=True) as handler:
        session.open_or_print(url, browser=True)
        handler.assert_called_once_with(url, new=2)
        assert url not in capsys.readouterr().out
    with patch("webbrowser.open", side_effect=OSError):
        session.open_or_print(url, browser=True)
        assert url in capsys.readouterr().out
    with patch("forge.studio.session.time.monotonic", return_value=float("inf")):
        assert not owner.exchange(b"access=" + urlsplit(url).fragment.encode())


async def test_reopen_and_switch(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fastapi")
    from forge.studio import server
    from forge.studio.session import private_directory

    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "index.html").touch()
    monkeypatch.setattr(server, "ASSETS", tmp_path)
    context = build_context(project_root=workspace, testing=True)
    pointer = private_directory(context) / "control"
    pointer.write_text("stale")
    launches: list[str] = []

    def launch(url: str, *, browser: bool) -> None:
        launches.append(url)

    monkeypatch.setattr(server, "open_or_print", launch)
    task = asyncio.create_task(server.serve(context, port=None, browser=False))
    try:
        async with asyncio.timeout(10):
            while not launches:
                if task.done():
                    await task
                await asyncio.sleep(0.025)
        await server.serve(context, port=None, browser=True)
        original, reopened = launches
        assert original != reopened
        origin = original.split("/_start")[0]
        assert reopened.startswith(origin + "/_start#")
        with monkeypatch.context() as settings:
            settings.setenv("FINTHESIS_DATA_ROOTS", str(tmp_path))
            with pytest.raises(FinThesisError, match="settings"):
                await server.serve(context, port=None, browser=False)
        with pytest.raises(FinThesisError, match="another port"):
            await server.serve(context, port=1, browser=False)
        assert len(launches) == 2
        async with httpx.AsyncClient(trust_env=False) as client:

            async def enter(url: str) -> str:
                target, ticket = url.split("#")
                origin = target.removesuffix("/_start")
                assert (await client.get(origin + "/api/v1/context")).status_code == 401
                result = await client.post(
                    target, data={"access": ticket}, headers={"origin": origin}
                )
                assert result.status_code == 204
                return (await client.get(origin + "/api/v1/context")).json()["environment"]

            assert await enter(reopened) == "testing"
            headers = {"origin": origin, "x-finthesis": "studio"}
            target = origin + "/api/v1/environment?target=production"
            response = await client.post(target, headers=headers, json={})
            assert response.status_code == 200
            other = response.json()
            assert not other.startswith(origin + "/")
            assert await enter(other) == "production"
            again = (await client.post(target, headers=headers, json={})).json()
            assert again.split("#")[0] == other.split("#")[0] and again != other
            assert (await client.get(origin + "/api/v1/context")).json()["environment"] == "testing"
            assert (await client.get(origin + "/api/v1/editor/instance/key")).status_code == 403
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    assert not pointer.exists()


async def test_reconnect_during_startup(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from forge.studio import server
    from forge.studio.session import Session

    class Serving(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()

    listener = ThreadingHTTPServer(("127.0.0.1", 0), Serving)
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    session = Session(listener.server_port)
    context = cast(ApplicationContext, SimpleNamespace(testing=True))
    owner = b"x" * 32
    pending = asyncio.create_task(server.reconnect(tmp_path, owner, None, context))
    await asyncio.sleep(0.075)
    assert not pending.done()
    async with server.control(tmp_path, session, owner):
        original = await pending
        repeat = await server.reconnect(tmp_path, owner, None, context)
        assert repeat != original
        for url in (original, repeat):
            body = b"access=" + urlsplit(url).fragment.encode()
            assert session.exchange(body)
            assert not session.exchange(body)
        with pytest.raises(
            FinThesisError, match="Configuration mismatch.*ft studio restart --testing"
        ):
            await server.reconnect(tmp_path, b"y" * 32, None, context)
    assert not (tmp_path / "control").exists()
    listener.shutdown()
    listener.server_close()


async def test_stalled_listener_releases_task() -> None:
    pytest.importorskip("fastapi")
    import uvicorn

    from forge.studio.session import wait_for_start

    server = uvicorn.Server(uvicorn.Config("unused"))
    stalled = asyncio.create_task(asyncio.sleep(60))
    with pytest.raises(FinThesisError, match="timed out"):
        await wait_for_start(server, stalled, startup_seconds=0.01)
    assert stalled.cancelled()
