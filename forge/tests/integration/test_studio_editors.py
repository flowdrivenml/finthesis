"""Authenticated editor launches use disposable projects and the test registry."""

import asyncio
import json
import stat
import subprocess
import sys
import tomllib
from dataclasses import replace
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
    from forge.studio.app import create_app
    from forge.studio.lab_profile import profile
    from forge.studio.session import Session

    context, project = workspace
    registry = await selected_registry_id(context.paths.root)
    app = FastAPI()
    app.include_router(marimo_server.router(context))
    app.include_router(lab.router(context))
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
                    launch.assert_not_called()
                state = first.raise_for_status().json()
                assert state["state"] == "ready" and state["instance"]
                assert state["url"].startswith("/api/v1/editor/" + state["instance"])
                assert "?" not in state["url"]
                assert state["instance"] == second.raise_for_status().json()["instance"]
                # Even an equivalent checkout configuration is a different Studio owner.
                other = create_app(replace(context), Session(0), browser=False)
                async with other.router.lifespan_context(other):
                    pass
                response = await client.get(route + "/status")
                assert response.json()["state"] == "ready"
                sessions = (await client.get("/editor/sessions")).raise_for_status().json()
                assert len(sessions) == 1
                assert sessions[0]["environment"] == "standard"
                assert sessions[0]["editor"] == editor
                with (
                    pytest.raises(FinThesisError, match="Notebook in use"),
                    editors.edit_guard(project, path.name),
                ):
                    pytest.fail("The editor child released its file lease too early")
                if editor == "marimo":
                    with editors.edit_guard(project, "other.py"):
                        pass
                else:
                    with (
                        pytest.raises(FinThesisError, match="Notebook in use"),
                        editors.edit_guard(project, "other.py"),
                    ):
                        pytest.fail("Lab access covers every project notebook")
                assert sessions[0]["notebook"] == (
                    payload["notebook"] if editor == "marimo" else None
                )
                owner = next(
                    s for s in lab.owned(context) if s.status.instance == state["instance"]
                )
                key = state["url"].rsplit("/", 1)[1]
                with pytest.raises(FinThesisError, match="changed"):
                    owner.handoff(state["instance"], key, "wrong")
                signed = await asyncio.to_thread(owner.handoff, state["instance"], key, registry)
                assert signed.status_code == 303
                assert "httponly" in signed.headers["set-cookie"].lower()
                assert "token=" not in signed.headers["location"]
                async with httpx.AsyncClient(trust_env=False) as guest:
                    assert (await guest.get(signed.headers["location"])).status_code in {
                        302,
                        303,
                        307,
                        401,
                        403,
                    }
                base = profile(context, project, registry)
                if editor == "marimo":
                    sessions = (await client.get(route + "/sessions")).json()
                    assert [s["notebook"] for s in sessions] == [payload["notebook"]]
                    (password,) = (base / "marimo").glob("*/runtime-*/password")
                    assert stat.S_IMODE(password.stat().st_mode) == 0o600
                    assert password.read_text() not in first.text + second.text
                    assert not (password.parent / "open.html").exists()
                assert (
                    await client.post(route + "/stop", json={"confirm": False})
                ).status_code == 422
                restart = {**payload, "confirm": True, "instance": state["instance"]}
                assert (
                    await client.post(route + "/restart", json={**restart, "confirm": False})
                ).status_code == 422
                with patch("forge.lab.environments.selected", return_value="missing"):
                    with pytest.raises(FinThesisError, match="restart"):
                        owner.open(context, registry, payload["notebook"])
                    with pytest.raises(FinThesisError, match="managed research environment"):
                        owner.open(
                            context, registry, payload["notebook"], restart=state["instance"]
                        )
                assert (
                    owner.status.instance == state["instance"]
                    and owner.process
                    and owner.process.ready()
                )
                restarted = (
                    (await client.post(route + "/restart", json=restart)).raise_for_status().json()
                )
                assert restarted["instance"] and restarted["instance"] != state["instance"]
                with pytest.raises(FinThesisError, match="changed"):
                    owner.open(context, registry, payload["notebook"], restart=state["instance"])
                with pytest.raises(FinThesisError, match="changed"):
                    owner.handoff(state["instance"], key, registry)
                stopped = await client.post(route + "/stop", json={"confirm": True})
                assert stopped.raise_for_status().json()["state"] == "stopped"
                with editors.edit_guard(project, path.name):
                    assert not list(base.rglob("runtime-*"))
                assert path.read_bytes() == original
    finally:
        await marimo_server.shutdown(context)
        await lab.shutdown(context)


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
        with patch("forge.studio.marimo_server.find_spec", return_value=None):
            with pytest.raises(FinThesisError, match="install"):
                owner.open(context, "registry", path)
            assert owner.inspect().state == "failed"
        initial = owner.open(context, "registry", path)
        with patch("forge.studio.marimo_server.find_spec", return_value=None):
            with pytest.raises(FinThesisError, match="install"):
                owner.open(context, "registry", path)
            assert owner.inspect() == initial
        with pytest.raises(OwnershipConflictError):
            contender.open(context, "registry", path)
        with pytest.raises(FinThesisError, match="ownership"):
            owner.open(context, "another registry", path)
        assert owner.inspect() == initial
        assert owner.process
        runtime = owner.process.runtime
        owner.process.child.terminate()
        owner.process.child.wait(timeout=15)
        assert owner.inspect().state == "failed"
        assert not runtime.exists()
        retry = owner.open(context, "registry", path)
        assert retry.state == "ready" and retry.instance != initial.instance
    finally:
        owner.stop()
        contender.stop()


def test_ruff_adopts_project_settings_without_overwriting_preferences(
    workspace: tuple[ApplicationContext, projects.Project],
) -> None:
    pytest.importorskip("ruff")
    from forge.studio.lab_profile import environment

    context, project = workspace
    base = Path.home() / "managed settings"
    env = environment(context, project, "registry", base / "first")
    settings = Path(env["JUPYTERLAB_SETTINGS_DIR"])
    formatter = settings / "jupyterlab_code_formatter/settings.jupyterlab-settings"
    plugin = settings / "@jupyter-lsp/jupyterlab-lsp/plugin.jupyterlab-settings"
    prefs = json.loads(plugin.read_text())
    prefs["language_servers"]["pylsp"]["priority"] = 83
    plugin.write_text(json.dumps(prefs))
    config = base / "ruff.toml"
    original = config.read_bytes()
    args = json.loads(formatter.read_text())["ruffformat"]["args"]
    assert args == [f"--config={config}"]
    source = project.directory / "pyproject.toml"
    source.write_text("[tool.ruff.format]\nquote-style = 'single'\n")
    environment(context, project, "registry", base / "second")
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", *args, "-"],
        input='message = "Hello"\n',
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
        cwd=project.directory,
    )
    assert result.stdout == "message = 'Hello'\n"
    assert json.loads(plugin.read_text()) == prefs
    source.write_text("[project]\nname = 'bounded'\n")
    environment(context, project, "registry", base / "third")
    assert config.read_bytes() == original
    config.write_text("line-length = 80\n")
    (project.directory / ".ruff.toml").write_text("line-length = 72\n")
    environment(context, project, "registry", base / "fourth")
    assert config.read_text() == "line-length = 80\n"


def test_foreground_editor_interrupt_stops_its_own_session(
    workspace: tuple[ApplicationContext, projects.Project],
) -> None:
    from forge.studio import lab

    context, project = workspace
    server = lab.Server(project.id)
    with (
        patch.object(server, "open", side_effect=KeyboardInterrupt),
        patch.object(server, "stop", wraps=server.stop) as stop,
    ):
        assert lab.run_cli(server, context, None, False) == 0
    stop.assert_called_once_with()
    assert server.inspect().state == "stopped"


def test_cli_assignment_persists_but_launch_override_does_not(
    workspace: tuple[ApplicationContext, projects.Project],
) -> None:
    from forge.cli.main import main
    from forge.lab import environments

    context, _ = workspace
    args = ["--project-root", str(context.paths.root), "research"]
    assert main([*args, "init", "alpha", "--environment", "missing"]) == 2
    assert not (context.paths.root / "research/alpha").exists()
    assert main([*args, "init", "alpha", "--environment", "standard"]) == 0
    assert main([*args, "notebook", "alpha", "review", "--environment", "standard"]) == 0
    project = projects.resolve(context.paths, "alpha")
    assert environments.override(project, "review.ipynb") == "standard"
    with patch("forge.studio.lab.open_cli", return_value=0) as launch:
        assert (
            main(
                [*args, "open", "alpha", "--notebook", "review.ipynb", "--environment", "standard"]
            )
            == 0
        )
        assert launch.call_args.kwargs["override"] == "standard"
        assert main([*args, "open", "alpha", "--notebook", "review.ipynb"]) == 0
        assert launch.call_args.kwargs["override"] is None
