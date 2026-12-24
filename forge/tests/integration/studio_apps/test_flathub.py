"""Flathub search against a fake server. No request leaves this computer."""

from typing import Any

import httpx
import pytest

from forge.shared.errors import FinThesisError

from .fakes import Machine

pytestmark = pytest.mark.integration


def hit(app: str, **more: Any) -> dict[str, Any]:
    return {
        "app_id": app,
        "name": app,
        "summary": "A tool",
        "project_license": "MIT",
        "is_free_license": True,
        "developer_name": "Someone",
        "verification_verified": True,
    } | more


@pytest.mark.anyio
async def test_search(
    machine: Machine, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[tuple[str, str, Any]] = []

    def server(method: str, url: str, **options: Any) -> httpx.Response:
        requests.append((method, url, options))
        hits = [
            hit("org.example.Open"),
            hit(
                "org.example.Closed",
                project_license="LicenseRef-proprietary=https://x",
                is_free_license=False,
            ),
            hit("org.example.NoLicense", project_license=""),
            hit("bad id;rm"),
        ]
        return httpx.Response(200, json={"hits": hits}, request=httpx.Request(method, url))

    machine.desktop(machine.flatpak, "org.example.Open")
    monkeypatch.setattr(httpx, "request", server)
    assert not requests
    found = (await client.get("/apps/flathub?q=database")).json()
    assert [a["id"] for a in found] == ["org.example.Open", "org.example.Closed"]
    assert found[0]["installed"] and found[0]["open_source"]
    assert found[1]["license"] == "Proprietary" and not found[1]["open_source"]
    filters = [r[2]["json"]["filters"][0]["value"] for r in requests]
    assert filters == ["development", "science"]
    assert all(r[2]["headers"]["User-Agent"] == "FinThesis-Studio" for r in requests)
    await client.get("/apps/flathub?q=Database")
    assert len(requests) == 2


@pytest.mark.anyio
async def test_install_needs_a_real_developer_app(
    machine: Machine, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def server(method: str, url: str, **_: Any) -> httpx.Response:
        app = url.rsplit("/", 1)[-1]
        if "/verification/" in url:
            return httpx.Response(200, json={"verified": False}, request=httpx.Request(method, url))
        if app == "org.example.Missing":
            return httpx.Response(404, request=httpx.Request(method, url))
        data = {
            "id": app,
            "name": "Example",
            "project_license": "MIT",
            "categories": ["Game" if app.endswith("Game") else "Development"],
        }
        return httpx.Response(200, json=data, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", server)
    for app, message in (("Missing", "not on Flathub"), ("Game", "developer and science")):
        with pytest.raises(FinThesisError, match=message):
            await client.post("/apps/review", json={"tool": f"flathub:org.example.{app}"})
    shown = (await client.post("/apps/review", json={"tool": "flathub:org.example.Ide"})).json()
    assert shown["command"].endswith("flathub org.example.Ide")
    assert any("not list this package as verified" in n for n in shown["notes"])


@pytest.mark.anyio
async def test_offline(machine: Machine, client: httpx.AsyncClient) -> None:
    with pytest.raises(FinThesisError, match="internet"):
        await client.get("/apps/flathub?q=database")
    assert (await client.get("/apps")).status_code == 200
    assert (await client.get("/apps/icon/zotero")).status_code == 200
