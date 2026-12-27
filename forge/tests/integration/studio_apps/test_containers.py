"""Tradoor as a container app, against a fake docker program."""

import json
import shutil
import socket
import time
from collections.abc import Iterator
from pathlib import Path

import anyio
import httpx
import pytest

from forge.studio.apps import catalogue, containers
from forge.studio.apps.routes import Apps

from .fakes import Machine

pytestmark = pytest.mark.integration
FAKE = Path(__file__).with_name("fake_docker.py")
PINNED = catalogue.tool("tradoor")


class Docker:
    def __init__(self, folder: Path, machine: Machine) -> None:
        self.folder = folder
        self.machine = machine
        folder.mkdir()
        self.program = machine.program("docker", FAKE.read_text())

    def set(self, flag: str, on: bool = True) -> None:
        if on:
            (self.folder / flag).touch()
        else:
            (self.folder / flag).unlink(missing_ok=True)

    def wait_for(self, command: str) -> None:
        deadline = time.monotonic() + 10
        while not any(call[0] == command for call in self.calls()):
            assert time.monotonic() < deadline
            time.sleep(0.05)

    def calls(self) -> list[list[str]]:
        path = self.folder / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def docker(machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Docker]:
    value = Docker(tmp_path / "docker", machine)
    monkeypatch.setenv("FAKE_DOCKER_DIR", str(value.folder))
    # The health check is the one real request: to the fake on this computer.
    real = httpx.Client

    def get(url: str, **options: object) -> httpx.Response:
        if not url.startswith("http://127.0.0.1:"):
            raise httpx.ConnectError("offline")
        with real(trust_env=False) as client:
            return client.get(url, timeout=2)

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(containers, "READY_SECONDS", 3.0)
    yield value
    pid = value.folder / "pid"
    if pid.exists():
        import os
        import signal

        os.kill(int(pid.read_text()), signal.SIGKILL)


async def install(client: httpx.AsyncClient, apps: Apps) -> dict[str, str]:
    reviewed = (await client.post("/apps/review", json={"tool": "tradoor"})).json()
    assert reviewed["runs"], reviewed
    assert (await client.post("/apps/install", json={"tool": "tradoor"})).status_code == 200
    apps.jobs.wait(30)
    job = apps.jobs.current()
    assert job
    return {"state": job.state, "message": job.message, "log": "\n".join(job.log)}


async def status(client: httpx.AsyncClient) -> dict[str, object]:
    return (await client.get("/apps/containers/tradoor")).json()


def app(apps: Apps) -> containers.App:
    return apps.hosted["tradoor"]


@pytest.mark.anyio
async def test_install_start_stop_and_the_port_stays(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    assert (await status(client))["state"] == "absent"
    assert not docker.calls(), "Nothing touches Docker before someone asks."
    assert (await install(client, apps))["state"] == "done"
    running = await status(client)
    port = running["port"]
    assert running["state"] == "running"
    assert running["url"] == f"http://localhost:{port}/"

    assert (await client.post("/apps/containers/tradoor/stop")).json()["state"] == "stopped"
    opened = (await client.post("/apps/containers/tradoor/open")).json()
    again = (await client.post("/apps/containers/tradoor/open")).json()
    assert opened["state"] == "starting" and again["state"] in ("starting", "ready")
    apps.jobs.wait(30)
    ups = [c for c in docker.calls() if "up" in c]
    # On a new database the server migrates alone, before anything else starts.
    assert ups[0][-1] == "server" and ups[1][-1] == "--remove-orphans"
    assert len(ups) == 4, "A double click starts it once: two steps to install, two to start."

    # A restarted Studio reads the same state and keeps the same port.
    later = Apps(apps.context)
    assert later.status("tradoor").state == "running"
    assert later.status("tradoor").port == port


@pytest.mark.anyio
async def test_only_this_computer_and_no_passwords_anywhere(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    result = await install(client, apps)
    secrets = app(apps).secrets()
    login, database = secrets["APP_LOGIN_PASSWORD"], secrets["APP_DB_PASSWORD"]
    assert len(login) >= 12 and login != database
    for name in ("env", "state.json"):
        assert (app(apps).folder / name).stat().st_mode & 0o777 == 0o600
    assert app(apps).folder.stat().st_mode & 0o777 == 0o700

    seen = [result["log"], json.dumps(docker.calls())]
    for path in ("/apps", "/apps/containers/tradoor", "/apps/containers/tradoor/log", "/apps/job"):
        seen.append((await client.get(path)).text)
    assert "•••" in seen[-2]
    assert not any(login in text or database in text for text in seen)
    asked = await client.post("/apps/containers/tradoor/password")
    assert asked.json() == {"password": login}
    assert asked.headers["cache-control"] == "no-store"

    compose = (containers.COMPOSE / "tradoor.yml").read_text()
    ports = [line.strip() for line in compose.splitlines() if ':8080"' in line]
    assert ports == ['- "127.0.0.1:${APP_PORT}:8080"']
    assert compose.count("ports:") == 1
    assert "latest" not in compose and "@sha256:" in compose


def test_shell_values_cannot_override_the_private_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_PORT", "80")
    monkeypatch.setenv("COMPOSE_FILE", "/tmp/other.yml")
    env = containers.environment()
    assert "APP_PORT" not in env and "COMPOSE_FILE" not in env


@pytest.mark.anyio
async def test_the_browser_cannot_choose_what_runs(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    await install(client, apps)
    for path, body in (
        ("remove", {"delete_data": False, "path": "/"}),
        ("update", {"version": "v9.9.9", "image": "evil"}),
        ("settings", {"stop_with_studio": True, "port": 80}),
    ):
        response = await client.post("/apps/containers/tradoor/" + path, json=body)
        assert response.status_code == 422 or path == "settings"
    with pytest.raises(containers.FinThesisError, match="not on offer"):
        app(apps).release_for("v9.9.9")
    built = [c for c in docker.calls() if c[0] == "build"]
    assert PINNED and PINNED.install.container
    assert built[0][-1] == (
        "https://github.com/tradoor-terminal/tradoor.git#" + PINNED.install.container.commit
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("flag", "reason"),
    [
        ("stopped", "not running"),
        ("forbidden", "not permitted"),
        ("arm", "cannot be built for arm64"),
    ],
)
async def test_docker_problems_block_the_review(
    client: httpx.AsyncClient, docker: Docker, flag: str, reason: str
) -> None:
    docker.set(flag)
    reviewed = (await client.post("/apps/review", json={"tool": "tradoor"})).json()
    assert reason in reviewed["blocked"] and not reviewed["runs"]
    assert reviewed["help"].startswith("https://")


@pytest.mark.anyio
async def test_docker_missing(client: httpx.AsyncClient, docker: Docker) -> None:
    docker.program.unlink()
    assert not shutil.which("docker")
    reviewed = (await client.post("/apps/review", json={"tool": "tradoor"})).json()
    assert reviewed["blocked"] == "Docker is not installed."


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("flag", "reason"),
    [
        ("fail-download", "download failed"),
        ("full-disk", "not enough free disk"),
        ("fail-up", "did not finish"),
        ("slow", "did not become ready"),
    ],
)
async def test_a_failed_install_says_why_and_can_be_retried(
    client: httpx.AsyncClient, apps: Apps, docker: Docker, flag: str, reason: str
) -> None:
    docker.set(flag)
    result = await install(client, apps)
    assert result["state"] == "failed" and reason in result["message"]
    state = await status(client)
    assert state["state"] == "failed" and not state["installed"]
    port = state["port"]
    docker.set(flag, False)
    assert (await install(client, apps))["state"] == "done"
    assert (await status(client))["port"] == port


@pytest.mark.anyio
async def test_cancel(client: httpx.AsyncClient, apps: Apps, docker: Docker) -> None:
    docker.set("building")
    await client.post("/apps/review", json={"tool": "tradoor"})
    await client.post("/apps/install", json={"tool": "tradoor"})
    await anyio.to_thread.run_sync(docker.wait_for, "build")
    assert (await status(client))["state"] == "busy"
    assert (await client.post("/apps/job/cancel")).status_code == 200
    apps.jobs.wait(30)
    job = apps.jobs.current()
    assert job and job.state == "cancelled"
    assert (await status(client))["state"] == "absent"


@pytest.mark.anyio
async def test_a_busy_port_is_explained_and_never_changed(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    await install(client, apps)
    port = (await status(client))["port"]
    assert isinstance(port, int)
    await client.post("/apps/containers/tradoor/stop")
    await anyio.sleep(0.2)
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", port))
        other.listen()
        await client.post("/apps/containers/tradoor/open")
        apps.jobs.wait(30)
        job = apps.jobs.current()
        assert job and f"Port {port} is in use" in job.message
    assert (await status(client))["port"] == port


def release(monkeypatch: pytest.MonkeyPatch, version: str = "v0.17.0") -> str:
    commit = "a" * 40
    monkeypatch.setattr(
        containers,
        "latest_release",
        lambda _: containers.Release(version=version, commit=commit),
    )
    return commit


@pytest.mark.anyio
async def test_one_click_update_backs_up_first(
    client: httpx.AsyncClient, apps: Apps, docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    await install(client, apps)
    commit = release(monkeypatch)
    offered = (await client.post("/apps/containers/tradoor/check")).json()["update"]
    assert offered == {"version": "v0.17.0", "reviewed": False}
    body = {"version": "v0.17.0"}
    assert (await client.post("/apps/containers/tradoor/update", json=body)).status_code == 200
    apps.jobs.wait(30)
    job = apps.jobs.current()
    assert job and job.state == "done", job
    state = await status(client)
    assert state["version"] == "v0.17.0" and state["state"] == "running" and not state["update"]
    (backup,) = (app(apps).folder / "backups").iterdir()
    assert backup.read_text() == "-- database\n" and backup.stat().st_mode & 0o777 == 0o600
    assert app(apps).secrets()["APP_IMAGE"].endswith(commit[:12])


@pytest.mark.anyio
async def test_a_failed_update_returns_to_the_old_version(
    client: httpx.AsyncClient, apps: Apps, docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    await install(client, apps)
    old = app(apps).secrets()["APP_IMAGE"]
    commit = release(monkeypatch)
    (docker.folder / "broken").write_text("finthesis-tradoor:" + commit[:12])
    await client.post("/apps/containers/tradoor/check")
    await client.post("/apps/containers/tradoor/update", json={"version": "v0.17.0"})
    apps.jobs.wait(30)
    job = apps.jobs.current()
    assert job and job.state == "failed" and "back on v0.16.1" in job.message, job
    assert (docker.folder / "restored").read_text() == "-- database\n"
    assert any("dropdb" in c for c in docker.calls())
    assert app(apps).secrets()["APP_IMAGE"] == old
    assert (await status(client))["state"] == "running"
    assert list((app(apps).folder / "backups").iterdir())


@pytest.mark.anyio
async def test_a_failed_backup_changes_nothing(
    client: httpx.AsyncClient, apps: Apps, docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    await install(client, apps)
    release(monkeypatch)
    docker.set("fail-backup")
    await client.post("/apps/containers/tradoor/check")
    await client.post("/apps/containers/tradoor/update", json={"version": "v0.17.0"})
    apps.jobs.wait(30)
    state = await status(client)
    assert state["version"] == "v0.16.1" and state["state"] == "running"
    assert not list((app(apps).folder / "backups").iterdir())
    assert not any("dropdb" in c for c in docker.calls())


@pytest.mark.anyio
async def test_remove_keeps_data_unless_told_otherwise(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    await install(client, apps)
    port = (await status(client))["port"]
    password = app(apps).secrets()["APP_DB_PASSWORD"]
    kept = (await client.post("/apps/containers/tradoor/remove", json={})).json()
    assert kept["state"] == "absent" and kept["data_kept"]
    assert (docker.folder / "volumes").read_text()
    assert not (docker.folder / "images").read_text()

    await install(client, apps)
    assert (await status(client))["port"] == port
    assert app(apps).secrets()["APP_DB_PASSWORD"] == password
    gone = await client.post("/apps/containers/tradoor/remove", json={"delete_data": True})
    assert gone.json()["state"] == "absent" and not gone.json()["data_kept"]
    assert not (docker.folder / "volumes").read_text()
    assert not app(apps).folder.exists()
    assert not any("prune" in c for c in docker.calls())


@pytest.mark.anyio
async def test_stop_with_studio_is_a_choice(
    client: httpx.AsyncClient, apps: Apps, docker: Docker
) -> None:
    await install(client, apps)
    apps.shutdown()
    assert (await status(client))["state"] == "running"
    await client.post("/apps/containers/tradoor/settings", json={"stop_with_studio": True})
    apps.shutdown()
    assert (await status(client))["state"] == "stopped"
