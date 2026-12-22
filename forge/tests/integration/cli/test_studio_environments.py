"""The local API and CLI share environment identities, locks and ownership."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from forge.cli.main import main
from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments.management import run_uv
from forge.lab.environments.selection import root
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context

pytestmark = pytest.mark.integration


@pytest.fixture
def paths(workspace: Path) -> ProjectPaths:
    return ProjectPaths.resolve(root=workspace)


@pytest.mark.parametrize(
    "spec",
    [
        "https://example.test/untrusted.whl",
        "--index-url",
        "../not-a-package",
        "ok;echo",
        "node @ git+https://example.test",
        "pytest>=8; python_version < '3'",
        "pytest[extra]",
        "finthesis",
        "example==1.0\n--find-links",
        "not/allowed",
        "pkg==file:local",
    ],
)
def test_untrusted_arguments_cannot_reach_uv(paths: ProjectPaths, spec: str) -> None:
    with patch("subprocess.run") as run:
        with pytest.raises(FinThesisError):
            env.create(paths, "test", packages=[spec])
        run.assert_not_called()


def test_protected_runtime_and_links(paths: ProjectPaths) -> None:
    assert env.interpreter(paths, "standard") == Path(sys.executable)
    with pytest.raises(FinThesisError, match="protected"):
        env.change(paths, "standard", "remove", ["ruff"])
    with pytest.raises(FinThesisError, match="protected"):
        env.delete(paths, "standard", confirm="standard")
    with pytest.raises(FinThesisError):
        env.create(paths, "standard")
    with pytest.raises(FinThesisError):
        env.create(paths, "trial", python="/usr/bin/python")
    with pytest.raises(FinThesisError):
        env.create(paths, "../trial")
    directory = root(paths)
    if directory.exists():
        directory.rmdir()
    directory.symlink_to(paths.root)
    with pytest.raises(FinThesisError, match="Linked"):
        env.inventory(paths)


def test_missing_environment_never_changes_selection(paths: ProjectPaths) -> None:
    project = projects.initialize(paths, "work")
    notebook = projects.notebook(paths, project.id, "activity")
    settings = project.directory / ".environments.json"
    settings.write_text(json.dumps({"environment": str(uuid4())}))
    missing = env.selected(project)
    with pytest.raises(FinThesisError, match="unavailable"):
        env.interpreter(paths, missing)
    env.assign(paths, project, "standard", notebook.name)
    assert env.override(project, notebook.name) == "standard"
    assert env.selected(project) == missing
    with pytest.raises(FinThesisError):
        env.assign(paths, project, missing, notebook.name)
    assert env.selected(project, notebook.name) == "standard"
    env.assign(paths, project, "standard")
    env.assign(paths, project, "", notebook.name)
    assert not env.override(project, notebook.name)
    assert str(paths.root) not in settings.read_text()
    with pytest.raises(FinThesisError):
        env.assign(paths, project, "standard", "../activity.ipynb")
    settings.unlink()
    settings.symlink_to(project.directory / "project.toml")
    with pytest.raises(FinThesisError, match="Linked"):
        env.selected(project)


@pytest.mark.asyncio
async def test_studio_identity_and_actions(paths: ProjectPaths) -> None:
    fastapi = pytest.importorskip("fastapi")
    from forge.studio.environments import router

    context = build_context(project_root=paths.root, testing=True)
    project = projects.initialize(paths, "quotes")
    app = fastapi.FastAPI()
    app.include_router(router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/environments/"
    ) as client:
        response = await client.get("http://test/environments")
        assert response.json()[0]["id"] == "standard"
        assignment = {"project": project.id, "environment": "standard"}
        assert (await client.post("assign", json=assignment)).status_code == 200
        assert env.selected(project) == "standard"
        assert (
            await client.post("standard/delete", json={"confirm": "standard"})
        ).status_code == 422
        assert (
            await client.post("create", json={"name": "bad", "path": "../other"})
        ).status_code == 422
        assert (
            await client.post(
                "create",
                json={
                    "name": "bad",
                    "lock": {"python": "3.13", "packages": [], "requested": [], "other": 1},
                },
            )
        ).status_code == 422


@pytest.mark.skipif(
    os.environ.get("FINTHESIS_TEST_ENVIRONMENTS") != "1",
    reason="Opt in with a cached uv development installation.",
)
def test_managed_research_packages(paths: ProjectPaths, capsys: pytest.CaptureFixture[str]) -> None:
    def cli(*args: str) -> str:
        assert main(["--json", "--project-root", str(paths.root), "env", *args]) == 0
        return capsys.readouterr().out

    # Presets may name libraries the baseline already provides.
    with pytest.raises(FinThesisError, match="incompatible with ruff"):
        env.create(paths, "bad", packages=["ruff==0.0.1"], offline=True)
    env_id = str(
        json.loads(cli("create", "first", "--package", "pytest", "--package", "ruff", "--offline"))[
            "id"
        ]
    )
    initial = env.interpreter(paths, env_id)
    first = env.details(paths, env_id)
    assert first.problem is None
    assert {p.name for p in first.packages if p.direct} == {"pytest"}
    assert json.loads(cli("packages", "first", "--search", "pytest"))[0]["direct"]
    # uv can compare versions from wheel names without fetching or installing them.
    wheels = paths.root / "wheels"
    wheels.mkdir()
    for package in ("pytest", "ruff"):
        (wheels / f"{package}-88.0.0-py3-none-any.whl").touch()

    def offline_listing(*args: str) -> str:
        if "--outdated" in args:
            assert "ruff" in args and "pytest" not in args
            return run_uv(*args, "--no-index", "--find-links", str(wheels), offline=True)
        return run_uv(*args, offline=True)

    with patch("forge.lab.environments.inventory.run_uv", offline_listing):
        assert json.loads(cli("packages", "first", "--outdated")) == [
            {"name": "pytest", "latest_version": "88.0.0"}
        ]
    project = projects.initialize(paths, "discovery")
    cli("assign", "first", project.name)
    assert env.selected(project) == env_id
    with pytest.raises(FinThesisError, match="Reassign"):
        env.delete(paths, env_id, confirm="first")
    cli("assign", "standard", project.id)
    with pytest.raises(FinThesisError, match="exact"):
        env.delete(paths, env_id, confirm="other")
    with env.lease(paths, env_id):
        with pytest.raises(FinThesisError, match="in use"):
            env.delete(paths, env_id, confirm="first")
        with pytest.raises(FinThesisError, match="in use"):
            env.change(paths, env_id, "install", ["pyright"], offline=True)
    # An incompatible version fails; a satisfied managed package is a no-op.
    with pytest.raises(FinThesisError):
        env.change(paths, env_id, "install", ["pytest==0.0.000"], offline=True)
    env.change(paths, env_id, "install", ["ruff"], offline=True)
    with pytest.raises(FinThesisError, match="managed"):
        env.change(paths, env_id, "install", ["ruff==0.0.1"], offline=True)
    assert env.interpreter(paths, env_id) == initial
    assert env.details(paths, env_id).lock == first.lock
    file = paths.root / "environment.lock.json"
    cli("export", "first", str(file))
    assert str(paths.root) not in file.read_text()
    copied = str(json.loads(cli("sync", "copy", str(file), "--offline"))["id"])
    assert copied != env_id
    assert env.details(paths, copied).lock == first.lock
    cli("install", "first", "pyright", "--offline")
    assert env.interpreter(paths, env_id) != initial
    assert not initial.exists()
    cli("update", "first", "pyright", "--offline")
    cli("remove", "first", "pytest", "--offline")
    assert {p.name for p in env.details(paths, env_id).packages if p.direct} == {"pyright"}
    assert env.details(paths, copied).lock == first.lock
    cli("delete", "copy", "--confirm", "copy")
    cli("delete", "first", "--confirm", "first")
    assert [entry.id for entry in env.inventory(paths)] == ["standard"]
