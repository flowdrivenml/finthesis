"""Installing, with fake programs only. Nothing is installed on this computer."""

# The fake programs are local files that answer at once.
# ruff: noqa: ASYNC240, ASYNC251

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from forge.lab import environments, projects
from forge.lab.environments import management, planning, selection
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.studio.apps import install
from forge.studio.apps.routes import Apps

from .fakes import Machine

pytestmark = pytest.mark.integration


def record(path: Path) -> str:
    return f"import json, sys\njson.dump(sys.argv[1:], open({str(path)!r}, 'w'))\n"


def fake_flatpak(machine: Machine, install_body: str, remotes: str = "flathub") -> None:
    machine.program(
        "flatpak",
        "import sys\n"
        f"if sys.argv[1] == 'remotes':\n    print({remotes!r})\n    raise SystemExit\n"
        + install_body,
    )


async def finish(apps: Apps, client: httpx.AsyncClient) -> dict[str, Any]:
    apps.jobs.wait(20)
    return (await client.get("/apps/job")).json()


async def review(client: httpx.AsyncClient, tool: str, **more: str) -> dict[str, Any]:
    reply = await client.post("/apps/review", json={"tool": tool, **more})
    reply.raise_for_status()
    return reply.json()


@pytest.mark.anyio
async def test_uv_tool_runs_exactly_what_was_shown(
    machine: Machine, apps: Apps, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    arguments = tmp_path / "arguments.json"
    program = str(machine.home / ".local/bin/aider")
    machine.program(
        "uv",
        record(arguments)
        + "import os, pathlib\n"
        + f"p = pathlib.Path({program!r}); p.parent.mkdir(parents=True, exist_ok=True)\n"
        + "p.write_text('#!/bin/sh\\n'); p.chmod(0o755)\n",
    )
    # Nothing runs before the command was reviewed.
    with pytest.raises(FinThesisError, match="Review"):
        await client.post("/apps/install", json={"tool": "aider"})
    shown = await review(client, "aider")
    assert shown["command"] == "uv tool install --python 3.12 --with pip aider-chat@latest"
    assert shown["runs"] and not arguments.exists()
    (await client.post("/apps/install", json={"tool": "aider"})).raise_for_status()
    job = await finish(apps, client)
    assert job["state"] == "done", job
    assert " ".join(["uv", *json.loads(arguments.read_text())]) == shown["command"]
    listed = (await client.get("/apps")).json()["apps"]
    assert next(a for a in listed if a["id"] == "aider")["action"] in ("open", "none")


@pytest.mark.anyio
async def test_flatpak_for_this_user_only(
    machine: Machine, apps: Apps, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    arguments = tmp_path / "arguments.json"
    target = machine.flatpak / "applications/dev.zed.Zed.desktop"
    fake_flatpak(
        machine,
        record(arguments)
        + "import pathlib\n"
        + f"p = pathlib.Path({str(target)!r}); p.parent.mkdir(parents=True, exist_ok=True)\n"
        + "p.write_text('[Desktop Entry]\\nType=Application\\nName=Zed\\nExec=/bin/true\\n')\n",
    )
    shown = await review(client, "zed")
    expected = ["install", "--user", "--noninteractive", "-y", "flathub", "dev.zed.Zed"]
    assert shown["command"] == " ".join(["flatpak", *expected])
    assert any("not list this package as verified" in note for note in shown["notes"])
    (await client.post("/apps/install", json={"tool": "zed"})).raise_for_status()
    assert (await finish(apps, client))["state"] == "done"
    assert json.loads(arguments.read_text()) == expected


@pytest.mark.anyio
async def test_missing_flatpak_or_flathub_is_explained(
    machine: Machine, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    shown = await review(client, "zed")
    assert "Flatpak is not installed" in shown["blocked"] and not shown["runs"]
    arguments = tmp_path / "arguments.json"
    fake_flatpak(machine, record(arguments), remotes="other")
    shown = await review(client, "zed")
    assert "not set up" in shown["blocked"] and not shown["runs"]
    assert shown["command"].startswith("flatpak remote-add --user")
    with pytest.raises(FinThesisError, match="Review"):
        await client.post("/apps/install", json={"tool": "zed"})
    assert not arguments.exists()


@pytest.mark.anyio
async def test_cancel_failure_and_one_at_a_time(
    machine: Machine, apps: Apps, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    survived = tmp_path / "survived"
    machine.program(
        "uv",
        f"import time\nprint('working', flush=True)\ntime.sleep(30)\nopen({str(survived)!r}, 'w')\n",
    )
    await review(client, "aider")
    await review(client, "py-spy")
    (await client.post("/apps/install", json={"tool": "aider"})).raise_for_status()
    with pytest.raises(FinThesisError, match="Aider is being installed"):
        await client.post("/apps/install", json={"tool": "py-spy"})
    for _ in range(200):
        if apps.jobs.current().log:  # pyright: ignore[reportOptionalMemberAccess]
            break
        time.sleep(0.05)
    started = time.monotonic()
    (await client.post("/apps/job/cancel")).raise_for_status()
    job = await finish(apps, client)
    assert job["state"] == "cancelled" and job["log"] == ["working"]
    assert time.monotonic() - started < 10 and not survived.exists()
    with pytest.raises(FinThesisError, match="Nothing"):
        await client.post("/apps/job/cancel")

    machine.program("uv", "raise SystemExit('error: could not resolve host pypi.org')\n")
    await review(client, "py-spy")
    (await client.post("/apps/install", json={"tool": "py-spy"})).raise_for_status()
    job = await finish(apps, client)
    assert job["state"] == "failed" and "internet" in job["message"]
    assert any("could not resolve" in line for line in job["log"])

    # An installer that reports success without installing is not believed.
    machine.program("uv", "")
    await review(client, "py-spy")
    (await client.post("/apps/install", json={"tool": "py-spy"})).raise_for_status()
    job = await finish(apps, client)
    assert job["state"] == "failed" and "cannot find" in job["message"]


@pytest.mark.anyio
async def test_distribution_packages_are_only_shown(
    machine: Machine, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ran = tmp_path / "ran"
    machine.program("sudo", f"open({str(ran)!r}, 'w')\n")
    release = tmp_path / "os-release"
    for text, command in (
        ('ID=ubuntu\nID_LIKE="debian"\n', "sudo apt install neovim"),
        ("ID=fedora\n", "sudo dnf install neovim"),
        ("ID=cachyos\nID_LIKE=arch\n", "sudo pacman -S neovim"),
        ("ID=void\n", ""),
    ):
        release.write_text(text)
        family = install.family(release)
        monkeypatch.setattr(install, "family", lambda family=family: family)
        shown = await review(client, "neovim")
        assert shown["command"] == command and not shown["runs"]
        monkeypatch.undo()
        monkeypatch.setenv("PATH", str(machine.bin))
    with pytest.raises(FinThesisError):
        await client.post("/apps/install", json={"tool": "neovim"})
    assert not ran.exists()


@pytest.mark.anyio
async def test_unknown_and_hostile_ids_do_nothing(
    machine: Machine, client: httpx.AsyncClient, tmp_path: Path
) -> None:
    ran = tmp_path / "ran"
    for name in ("uv", "flatpak", "sh", "rm"):
        machine.program(name, f"open({str(ran)!r}, 'a')\n")
    for tool in (
        "zed; rm -rf /",
        "$(id)",
        "a|b",
        "../zed",
        "flathub:org.x.Y;rm",
        "flathub:--system",
        "flathub:../../etc",
        "nothing",
        "app.nothing",
    ):
        for path in ("/apps/review", "/apps/install", "/apps/open"):
            try:
                reply = await client.post(path, json={"tool": tool})
                assert reply.status_code == 422, (path, tool)
            except FinThesisError:
                pass
    extra = await client.post("/apps/install", json={"tool": "zed", "command": "rm"})
    assert extra.status_code == 422
    assert not ran.exists()


@pytest.mark.anyio
async def test_project_package_in_standard_research(
    apps: Apps, client: httpx.AsyncClient, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = projects.initialize(ProjectPaths.resolve(root=workspace), "Liquidity")
    calls: list[object] = []

    def create(_: object, name: str, *, packages: list[str], progress: object) -> Any:
        calls.append(("create", name, packages))
        return SimpleNamespace(id="made")

    monkeypatch.setattr(environments, "create", create)
    monkeypatch.setattr(environments, "assign", lambda _p, _r, made: calls.append(made))
    with pytest.raises(FinThesisError, match="open a project"):
        await client.post("/apps/review", json={"tool": "tensorboard"})
    shown = await review(client, "tensorboard", project=project.id)
    assert shown["method"] == "new_environment" and not calls
    assert shown["command"].splitlines() == [
        "ft env create Liquidity --package tensorboard",
        "ft env assign Liquidity Liquidity",
    ]
    body = {"tool": "tensorboard", "project": project.id}
    monkeypatch.setattr(install, "environment_has", lambda *_: True)
    (await client.post("/apps/install", json=body)).raise_for_status()
    assert (await finish(apps, client))["state"] == "done"
    assert calls == [("create", "Liquidity", ["tensorboard"]), "made"]


@pytest.mark.anyio
async def test_project_package_uses_the_reviewed_plan(
    apps: Apps, client: httpx.AsyncClient, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    project = projects.initialize(paths, "one")
    projects.initialize(paths, "two")
    applied: list[tuple[str, str, bool]] = []
    change = SimpleNamespace(name="tensorboard", proposed_version="2.22.0", action="install")
    preview = SimpleNamespace(plan_id="plan-1", messages=[], changes=[change])
    has: list[bool] = [False]
    monkeypatch.setattr(install, "environment_has", lambda *_: has[0])
    monkeypatch.setattr(environments, "selected", lambda *_: "env-id")
    monkeypatch.setattr(selection, "load", lambda *_: SimpleNamespace(name="research"))
    monkeypatch.setattr(planning, "preview", lambda *_, **__: preview)

    def apply(_: object, environment: str, plan: str, **__: object) -> None:
        applied.append((environment, plan, management.cancellation.get() is not None))
        has[0] = True

    monkeypatch.setattr(planning, "apply_preview", apply)
    shown = await review(client, "tensorboard", project=project.id)
    assert shown["command"] == "ft env install research tensorboard"
    assert shown["changes"] == ["tensorboard 2.22.0 (install)"]
    assert "This environment is also used by two." in shown["notes"]
    body = {"tool": "tensorboard", "project": project.id}
    (await client.post("/apps/install", json=body)).raise_for_status()
    assert (await finish(apps, client))["state"] == "done"
    assert applied == [("env-id", "plan-1", True)]

    # A tool can go into a chosen environment, with or without a project.
    has[0] = False
    chosen = "01234567-89ab-cdef-0123-456789abcdef"
    shown = await review(client, "py-spy", environment=chosen)
    assert shown["command"] == "ft env install research py-spy"
    assert shown["where"] == "Environment “research”."
    computer = await review(client, "py-spy")
    assert computer["command"] == "uv tool install py-spy"
    body = {"tool": "py-spy", "environment": chosen}
    (await client.post("/apps/install", json=body)).raise_for_status()
    assert (await finish(apps, client))["state"] == "done"
    assert applied[-1] == (chosen, "plan-1", True)
    with pytest.raises(FinThesisError, match="already in"):
        await review(client, "py-spy", environment=chosen)
    with pytest.raises(FinThesisError, match="cannot be added"):
        await review(client, "zed", environment=chosen)
    bad = await client.post("/apps/review", json={"tool": "py-spy", "environment": "a; rm"})
    assert bad.status_code == 422


def test_a_running_uv_can_be_cancelled(machine: Machine, tmp_path: Path) -> None:
    survived = tmp_path / "survived"
    machine.program("uv", f"import time\ntime.sleep(30)\nopen({str(survived)!r}, 'w')\n")
    event = threading.Event()
    token = management.cancellation.set(event)
    try:
        threading.Timer(0.5, event.set).start()
        started = time.monotonic()
        with pytest.raises(FinThesisError, match="cancelled"):
            management.run_uv("sync")
        assert time.monotonic() - started < 10 and not survived.exists()
    finally:
        management.cancellation.reset(token)
