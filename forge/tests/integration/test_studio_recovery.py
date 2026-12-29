"""Restarting Studio from its own page. Nothing here needs a database."""

# pyright: reportPrivateUsage=false

import os
import signal
import subprocess
import sys
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from forge.cli.main import build_parser
from forge.startup.context import ApplicationContext, build_context
from forge.studio import app as studio
from forge.studio import lab, recovery
from forge.studio.session import Session


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    checkout = tmp_path / "checkout"
    (checkout / "forge").mkdir(parents=True)
    (checkout / "engine").mkdir()
    (checkout / "forge/pyproject.toml").touch()
    for name in ("HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name))
    yield checkout


@asynccontextmanager
async def open_studio(
    root: Path,
    *,
    testing: bool = False,
    restarter: recovery.Restarter | None = None,
    restarted: bool = False,
) -> AsyncGenerator[tuple[httpx.AsyncClient, ApplicationContext]]:
    context = build_context(project_root=root, testing=testing)
    session = Session(8123)
    app = studio.create_app(
        context, session, browser=False, restarter=restarter, restarted=restarted
    )
    if restarter:
        restarter.work.append(recovery.Work(context, list))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin,
        cookies={session.cookie: session.secret()},
        headers={"origin": session.origin, "x-finthesis": "studio"},
    ) as client:
        yield client, context


def manifest(folder: Path, content: str = "{}") -> Path:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(content)
    return folder


async def review(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/admin/migrate/preview", json={})
    assert response.status_code == 200, response.text
    return response.json()


async def confirm(client: httpx.AsyncClient, plan: dict[str, Any]) -> httpx.Response:
    return await client.post(
        "/api/v1/admin/migrate/confirm", json={"id": plan["id"], "target": plan["target"]}
    )


@pytest.mark.anyio
async def test_sign_in_and_origin_are_required(root: Path) -> None:
    async with open_studio(root, restarter=recovery.Restarter(lambda automatic: None)) as (
        client,
        _,
    ):
        posts = ("/api/v1/recovery/restart",)
        for route in posts:
            body: dict[str, object] = {}
            for headers in ({"origin": "https://evil.test"}, {"x-finthesis": "no"}):
                assert (await client.post(route, json=body, headers=headers)).status_code == 403
        client.cookies.clear()
        for route in posts:
            assert (await client.post(route, json={})).status_code == 401
        for route in ("/api/v1/recovery/running",):
            assert (await client.get(route)).status_code == 401


class Notebook:
    editor = "marimo"
    notebook = "notebooks/study.py"

    def __init__(self, closes: bool) -> None:
        self.closes = closes
        self.asked = 0

    def inspect(self) -> SimpleNamespace:
        return SimpleNamespace(state="running")

    def close(self) -> bool:
        self.asked += 1
        return self.closes


@pytest.mark.anyio
async def test_restart_waits_for_jobs_and_saved_notebooks(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[bool] = []
    restarter = recovery.Restarter(asked.append)
    notebook = Notebook(closes=False)

    def owned(context: ApplicationContext) -> list[Notebook]:
        return [notebook]

    monkeypatch.setattr(lab, "owned", owned)
    async with open_studio(root, restarter=restarter) as (client, context):
        running = (await client.get("/api/v1/recovery/running")).json()
        assert running["notebooks"] == ["marimo · notebooks/study.py · Production"]
        assert running["jobs"] == [] and running["available"]
        assert running["command"].endswith("studio restart --production")

        async def restart(saved: bool) -> httpx.Response:
            return await client.post("/api/v1/recovery/restart", json={"saved": saved})

        restarter.work[-1] = recovery.Work(context, lambda: ["A data download"])
        busy = await restart(True)
        assert busy.status_code == 409 and "A data download" in busy.json()["detail"]
        assert notebook.asked == 0

        restarter.work[-1] = recovery.Work(context, list)
        assert (await restart(False)).status_code == 409 and notebook.asked == 0
        stuck = await restart(True)
        assert stuck.status_code == 409 and "Nothing was force-stopped" in stuck.json()["detail"]
        assert not asked

        notebook.closes = True
        assert (await restart(True)).status_code == 202
        assert asked == [False]


@pytest.mark.anyio
async def test_restarting_by_itself_is_careful_and_happens_once(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[bool] = []
    notebooks = [Notebook(closes=True)]

    def owned(context: ApplicationContext) -> list[Notebook]:
        return notebooks

    monkeypatch.setattr(lab, "owned", owned)
    body = {"saved": True, "automatic": True}
    async with open_studio(root, restarter=recovery.Restarter(asked.append)) as (client, _):
        assert (await client.post("/api/v1/recovery/restart", json=body)).status_code == 409
        assert notebooks[0].asked == 0
        notebooks.clear()
        assert (await client.post("/api/v1/recovery/restart", json=body)).status_code == 202
        assert asked == [True]
    async with open_studio(root, restarter=recovery.Restarter(asked.append), restarted=True) as (
        client,
        _,
    ):
        again = await client.post("/api/v1/recovery/restart", json=body)
        assert again.status_code == 409 and asked == [True]


def test_closing_a_notebook_never_kills_it() -> None:
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
            "print('ready', flush=True); time.sleep(60)",
        ],
        stdout=subprocess.PIPE,
    )
    try:
        assert child.stdout and child.stdout.readline()
        server = lab.Server("example")
        server.process = SimpleNamespace(child=child)  # pyright: ignore[reportAttributeAccessIssue]
        assert not server.close(seconds=0.5)
        assert child.poll() is None and server.process
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait()


def test_restart_runs_ft_studio_restart_and_keeps_the_session(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = build_context(project_root=root, testing=True)
    command = recovery.relaunch_command(context, 8123)
    arguments = build_parser().parse_args(command[command.index("--project-root") :])
    assert (arguments.studio_action, arguments.port, arguments.testing) == ("restart", 8123, True)
    assert arguments.no_browser

    ran: list[list[str]] = []

    def replace_process(path: str, argv: list[str]) -> None:
        ran.append(argv)

    monkeypatch.setattr(os, "execv", replace_process)
    monkeypatch.setenv(recovery.RESUME, "")
    left = {"root": str(context.paths.root), "testing": True, "secret": "s"}
    recovery.relaunch(command, left)
    assert ran == [command]
    assert all("secret" not in part for part in command)
    assert recovery.take_resume(context) == left
    assert recovery.RESUME not in os.environ and recovery.take_resume(context) == {}
