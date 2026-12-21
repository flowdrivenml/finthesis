"""Authenticated editor launches use disposable projects and the test registry."""

import asyncio
import stat
import tomllib
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from forge.lab import editors, projects
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.fixture
def workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ApplicationContext, projects.Project]:
    pytest.importorskip("fastapi")
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "engine").mkdir()
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    context = build_context(project_root=tmp_path, testing=True)
    return context, projects.initialize(context.paths, "liquidity")


@pytest.mark.asyncio
async def test_project_editors(
    workspace: tuple[ApplicationContext, projects.Project],
) -> None:
    pytest.importorskip("marimo")
    pytest.importorskip("jupyterlab")
    from fastapi import FastAPI

    from forge.studio import lab, marimo_server
    from forge.studio.lab_profile import profile

    context, project = workspace
    registry = await selected_registry_id(context.paths.root)
    app = FastAPI()
    app.include_router(marimo_server.router(context, browser=True))
    app.include_router(lab.router(context, browser=True))
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    try:
        async with client:
            choices: list[tuple[editors.Editor, str]] = [("marimo", "marimo"), ("jupyter", "lab")]
            for editor, segment in choices:
                path = editors.notebook(context.paths, project.id, "analysis", editor)
                original = path.read_bytes()
                route = f"/projects/{project.id}/{segment}"
                payload = {"notebook": "notebooks/" + path.name}
                with patch("webbrowser.open", return_value=True) as launch:
                    first, second = await asyncio.gather(
                        client.post(route + "/open", json=payload),
                        client.post(route + "/open", json=payload),
                    )
                    launch.assert_called_once()
                    assert launch.call_args.args[0].startswith("file://")
                state = first.raise_for_status().json()
                assert state["state"] == "ready" and state["instance"]
                assert state["url"].startswith("http://127.0.0.1:")
                assert "?" not in state["url"]
                assert state["instance"] == second.raise_for_status().json()["instance"]
                response = await client.get(route + "/status")
                assert response.json()["state"] == "ready"
                async with httpx.AsyncClient(trust_env=False) as guest:
                    assert (await guest.get(state["url"])).status_code in {302, 303, 307, 401, 403}
                base = profile(context, project, registry)
                if editor == "marimo":
                    sessions = (await client.get(route + "/sessions")).json()
                    assert [s["notebook"] for s in sessions] == [payload["notebook"]]
                    (password,) = (base / "marimo").glob("*/runtime-*/password")
                    assert stat.S_IMODE(password.stat().st_mode) == 0o600
                    assert password.read_text() not in first.text + second.text
                    assert stat.S_IMODE((password.parent / "open.html").stat().st_mode) == 0o600
                assert (
                    await client.post(route + "/stop", json={"confirm": False})
                ).status_code == 422
                stopped = await client.post(route + "/stop", json={"confirm": True})
                assert stopped.raise_for_status().json()["state"] == "stopped"
                assert not list(base.rglob("runtime-*"))
                assert path.read_bytes() == original
    finally:
        await marimo_server.shutdown()
        await lab.shutdown()


def test_editor_config(
    workspace: tuple[ApplicationContext, projects.Project], monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge.studio import lab, marimo_profile, marimo_server

    context, project = workspace
    monkeypatch.setenv("MARIMO_TOKEN_PASSWORD", "unrelated")
    personal = Path.home() / ".marimo.toml"
    personal.write_text("# personal")
    folder = Path.home() / "settings"
    env = marimo_profile.configure(context, project, "registry", folder)
    assert "MARIMO_TOKEN_PASSWORD" not in env
    assert env["FINTHESIS_RESEARCH_REGISTRY"] == "testing:registry"
    assert env["FINTHESIS_RESEARCH_PROJECT"] == project.id
    managed = folder / ".marimo.toml"
    defaults = tomllib.loads(managed.read_text())
    assert defaults["runtime"]["auto_instantiate"] is False
    assert defaults["runtime"]["on_cell_change"] == "lazy"
    assert defaults["language_servers"]["pylsp"]["enable_ruff"]
    assert defaults["ai"]["enabled"] is False
    managed.write_text("# preferences")
    marimo_profile.configure(context, project, "registry", folder)
    assert managed.read_text() == "# preferences" and personal.read_text() == "# personal"
    path = editors.notebook(context.paths, project.id, "draft", "marimo")
    assert marimo_server.choose(project, None) == "notebooks/" + path.name
    with pytest.raises(FinThesisError):
        marimo_server.choose(project, "../" + path.name)
    with pytest.raises(FinThesisError):
        lab.destination(project, "notebooks/" + path.name)


def test_retry_and_ownership(
    workspace: tuple[ApplicationContext, projects.Project],
) -> None:
    pytest.importorskip("marimo")
    from forge.shared.ownership import OwnershipConflictError
    from forge.studio.marimo_server import MarimoServer

    context, project = workspace
    name = editors.notebook(context.paths, project.id, "draft", "marimo").name
    path = "notebooks/" + name
    owner = MarimoServer(project.id, path)
    contender = MarimoServer(project.id, path)
    try:
        initial = owner.open(context, "registry", path, False)
        with pytest.raises(OwnershipConflictError):
            contender.open(context, "registry", path, False)
        with pytest.raises(FinThesisError, match="ownership"):
            owner.open(context, "another registry", path, False)
        assert owner.inspect() == initial
        assert owner.process
        runtime = owner.process.runtime
        owner.process.child.terminate()
        owner.process.child.wait(timeout=15)
        assert owner.inspect().state == "failed"
        assert not runtime.exists()
        retry = owner.open(context, "registry", path, False)
        assert retry.state == "ready" and retry.instance != initial.instance
    finally:
        owner.stop()
        contender.stop()
