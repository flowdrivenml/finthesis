"""Profile review is isolated from installed definitions and stale writes."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.application.profiles import draft_path
from forge.historical.profiles import service as profiles
from forge.startup.context import ApplicationContext, build_context
from forge.studio import profile_routes

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]
ID = "example_exchange.equity.equity.trades"
ROOT = Path(__file__).resolve().parents[4]
PATH = f"/profiles/{ID}"


@pytest.fixture
def context(workspace: Path) -> ApplicationContext:
    app = build_context(project_root=workspace, testing=True)
    file = profiles.installed(app.paths, ID)
    file.parent.mkdir(parents=True)
    file.write_bytes((ROOT / "docs/content/examples/catalogue" / file.name).read_bytes())
    return app


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(profile_routes.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        yield session


async def test_profile_discovery_clone_and_fields(client: httpx.AsyncClient) -> None:
    assert (await client.get("/profiles")).raise_for_status().json()["installed"] == [ID]
    source = (await client.get(PATH)).raise_for_status().json()
    new = "/profiles/other.equity.equity.trades"
    body = {"original": ID, "version": source["version"]}
    assert (
        await client.post(new + "/draft", json={**body, "version": "0" * 64})
    ).status_code == 409
    draft = (await client.post(new + "/draft", json=body)).raise_for_status().json()
    assert draft["name"] == "other.equity.equity.trades"
    assert (await client.post(new + "/draft", json=body)).status_code == 409
    form = (
        (
            await client.post(
                new + "/form",
                json={"text": draft["text"], "changes": {"format_code": '"OTHER-T1"'}},
            )
        )
        .raise_for_status()
        .json()
    )
    assert 'format_code = "OTHER-T1"' in form["text"]
    assert form["text"].startswith("# Synthetic format")
    assert any(field["key"] == "source--format" for field in form["fields"])
    assert (await client.get(PATH)).json() == source
    assert (await client.post("/profiles/bad.toml/draft", json={})).status_code == 422


async def test_reject_stale_or_unvalidated_draft(
    client: httpx.AsyncClient, context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = (await client.get(PATH)).raise_for_status().json()
    request = {
        "text": source["text"] + "\n# Reviewed\n",
        "version": source["version"],
        "draft": False,
    }
    assert (await client.post(PATH + "/save", json=request)).status_code == 409
    draft = (
        (await client.post(PATH + "/draft", json={"original": ID, "version": source["version"]}))
        .raise_for_status()
        .json()
    )
    request["draft"] = True
    failed = await client.post(PATH + "/save", json=request)
    assert failed.status_code == 422 and "ft engine build normalize" in failed.text
    target = draft_path(context.paths, ID)
    assert target.read_text() == draft["text"]

    def validation(paths: Any, path: Path) -> dict[str, Any]:
        target.write_text("# Edited elsewhere")
        return {**profiles.inspect(path), "engine": {"fingerprint": "verified"}}

    from forge.shared.errors import FinThesisError

    monkeypatch.setattr(profiles, "validate", validation)
    with pytest.raises(FinThesisError, match="changed during editing"):
        await client.post(PATH + "/save", json=request)
    assert target.read_text() == "# Edited elsewhere"
    assert (await client.post(PATH + "/save", json=request)).status_code == 409
    assert (
        await client.post(
            PATH + "/install", json={"registry": "0" * 36, "version": source["version"]}
        )
    ).status_code == 409


async def test_profile_symlink_and_platform_guard(
    client: httpx.AsyncClient, context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = profiles.installed(context.paths, ID)
    destination = draft_path(context.paths, ID)
    destination.parent.mkdir(parents=True)
    destination.symlink_to(source)
    from forge.shared.errors import FinThesisError

    with pytest.raises(FinThesisError, match="Unsafe profile path"):
        await client.get(PATH + "?draft=true")
    monkeypatch.setattr(profile_routes.platform, "system", lambda: "unsupported")
    assert not (await client.get("/profiles")).raise_for_status().json()["supported"]
    assert (
        await client.post("/profiles/other.equity.equity.trades/draft", json={})
    ).status_code == 409
