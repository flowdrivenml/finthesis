"""The settings and checks pages."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext, build_context
from forge.studio import system

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


@pytest.fixture
def context(workspace: Path) -> ApplicationContext:
    config = workspace / "data/.config/forge/finthesis.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[presentation]\neditor = "/private/editor"\n')
    context = build_context(project_root=workspace, testing=True, config_file=config)
    context.paths.ensure_application_directories()
    return context


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(system.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        yield session


async def test_settings(client: httpx.AsyncClient) -> None:
    result = (await client.get("/configuration")).raise_for_status()
    assert "private" not in result.text
    editor = next(item for item in result.json() if item["field"] == "presentation.editor")
    assert editor["value"] == "Configured" and editor["source"] == "Application TOML"
    assert not editor["editable"]
    assert (await client.get("/configuration?section=unknown")).status_code == 422
    checks = (await client.get("/diagnostics")).raise_for_status().json()
    assert "checkout" not in checks and "interpreter" not in checks
    assert checks["Engine · merge"] == "missing" and checks["environment"] == "Testing"


async def test_edit_settings(context: ApplicationContext, client: httpx.AsyncClient) -> None:
    config = context.paths.settings_file
    before = config.read_bytes()
    version = (await client.get("/configuration")).raise_for_status().json()[0]["version"]
    edit = {
        "section": "application",
        "field": "http.max_concurrent",
        "value": "7",
        "version": version,
    }
    for key in ["version", "presentation.editor", "storage.data_root", "http.token", "../file"]:
        response = await client.post("/configuration/preview", json={**edit, "field": key})
        assert response.status_code == 403
    for value in ["-1", "900", "pwd", "/tmp", None]:
        response = await client.post("/configuration/preview", json={**edit, "value": value})
        assert response.status_code == 422
    review = (await client.post("/configuration/preview", json=edit)).raise_for_status().json()
    assert review["before"] == "4" and review["after"] == "7"
    assert config.read_bytes() == before
    confirmation = {"id": review["id"]}
    (await client.post("/configuration/confirm", json=confirmation)).raise_for_status()
    assert (await client.post("/configuration/confirm", json=confirmation)).status_code == 409
    assert (await client.post("/configuration/preview", json=edit)).status_code == 409
    assert before in config.read_bytes()
    assert context.settings.http.max_concurrent == 4
    current = (await client.get("/configuration")).raise_for_status().json()
    field = next(item for item in current if item["field"] == edit["field"])
    assert field["reset"] and field["value"] == "7"
    reset = {**edit, "value": None, "version": field["version"]}
    review = (await client.post("/configuration/preview", json=reset)).raise_for_status().json()
    assert review["after"] == "4" and review["source"] == "Default"
    (await client.post("/configuration/confirm", json={"id": review["id"]})).raise_for_status()
    assert "max_concurrent" not in config.read_text()


async def test_settings_conflicts(context: ApplicationContext, client: httpx.AsyncClient) -> None:
    config = context.paths.settings_file
    version = (await client.get("/configuration")).raise_for_status().json()[0]["version"]
    edit = {
        "section": "application",
        "field": "presentation.mode",
        "value": "silent",
        "version": version,
    }

    async def review() -> dict[str, str]:
        result = (await client.post("/configuration/preview", json=edit)).raise_for_status()
        return {"id": result.json()["id"]}

    first = await review()
    with WorkspaceOwnership(context.paths):
        assert (await client.post("/configuration/confirm", json=first)).status_code == 409
    second = await review()
    config.write_text("# external edit")
    assert (await client.post("/configuration/confirm", json=second)).status_code == 409
    assert config.read_text() == "# external edit"


async def test_custom_file_not_editable(workspace: Path) -> None:
    custom = workspace / "private.toml"
    custom.write_text('[presentation]\neditor="/private/editor"')
    context = build_context(project_root=workspace, testing=True, config_file=custom)
    app = FastAPI()
    app.include_router(system.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = (await client.get("/configuration")).raise_for_status()
        assert "private" not in response.text
        assert not any(item["editable"] for item in response.json())
