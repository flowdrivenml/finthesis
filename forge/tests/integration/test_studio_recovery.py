"""Every registry state on temporary files, the reviewed update and the restart."""

# pyright: reportPrivateUsage=false

import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, closing
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from forge.cli.main import build_parser
from forge.shared.database import migrations
from forge.shared.database.connection import database_dsn
from forge.shared.database.sqlite import open_database
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext, build_context
from forge.studio import app as studio
from forge.studio import lab, recovery
from forge.studio.session import Session

CORE = files("forge.shared.database").joinpath("sql", "core")
LAST = len(migrations.load_migrations())


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    checkout = tmp_path / "checkout"
    (checkout / "forge").mkdir(parents=True)
    (checkout / "engine").mkdir()
    (checkout / "forge/pyproject.toml").touch()
    for name in ("HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name))
    # The shared setup makes a Testing database. These tests start with none.
    remove(database(checkout, testing=True))
    yield checkout


def database(root: Path, testing: bool = False) -> Path:
    return Path(database_dsn(root, testing=testing))


def remove(path: Path) -> None:
    for name in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        name.unlink(missing_ok=True)


def current(root: Path, testing: bool = False) -> None:
    migrations.migrate_database(project_root=root, testing=testing)


def older(root: Path, testing: bool = False) -> None:
    folder = root.parent / "older"
    folder.mkdir(exist_ok=True)
    for name in sorted(p.name for p in CORE.iterdir() if p.name.endswith(".sql"))[:-1]:
        shutil.copyfile(str(CORE.joinpath(name)), folder / name)
    migrations.migrate_database(folder, project_root=root, testing=testing)


def applied(path: Path) -> list[int]:
    with closing(sqlite3.connect(path)) as db:
        return [
            row[0]
            for row in db.execute("SELECT version FROM forge_meta_schema_migrations ORDER BY 1")
        ]


@asynccontextmanager
async def open_studio(
    root: Path, *, testing: bool = False, restarter: recovery.Restarter | None = None
) -> AsyncGenerator[tuple[httpx.AsyncClient, ApplicationContext]]:
    context = build_context(project_root=root, testing=testing)
    session = Session(8123)
    app = studio.create_app(context, session, browser=False, restarter=restarter)
    if restarter:
        restarter.work.append(recovery.Work(context, list))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin,
        cookies={session.cookie: session.secret()},
        headers={"origin": session.origin, "x-finthesis": "studio"},
    ) as client:
        yield client, context


async def state(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get("/api/v1/recovery")
    response.raise_for_status()
    return response.json()


async def blocked(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/projects")
    assert response.status_code == 409 and "Registry unavailable" in response.json()["detail"]


@pytest.mark.anyio
@pytest.mark.parametrize("empty", [False, True])
async def test_missing_is_never_created(root: Path, empty: bool) -> None:
    path = database(root)
    if empty:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    async with open_studio(root) as (client, _):
        found = await state(client)
        assert found["state"] == "missing"
        assert found["command"].endswith("database migrate --production")
        await blocked(client)
        assert (await client.post("/api/v1/admin/migrate/preview", json={})).status_code == 403
    assert (path.read_bytes() == b"") if empty else not path.exists()


@pytest.mark.anyio
async def test_restart_is_needed_once_the_database_is_ready(root: Path) -> None:
    async with open_studio(root) as (client, _):
        current(root)
        assert (await state(client))["state"] == "restart"
        await blocked(client)
    async with open_studio(root) as (client, _):
        assert (await state(client))["state"] == "ok"
        assert (await client.get("/api/v1/projects")).status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("damage", "expected"),
    [("garbage", "damaged"), ("table", "damaged"), ("newer", "newer"), ("purpose", "different")],
)
async def test_unusable_databases_are_left_alone(root: Path, damage: str, expected: str) -> None:
    current(root)
    path = database(root)
    if damage == "garbage":
        path.write_bytes(b"not a database " * 200)
    elif damage == "purpose":
        current(root, testing=True)
        shutil.copyfile(database(root, testing=True), path)
    else:
        with closing(open_database(path)) as db:
            if damage == "newer":
                db.execute(
                    "INSERT INTO forge_meta_schema_migrations(stream,version,name,checksum) "
                    "VALUES ('core',?,'9999_later.sql',?)",
                    (LAST + 1, "0" * 64),
                )
            else:
                table = db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
                ).fetchone()[0]
                db.execute(f'DROP INDEX "{table}"')
    before = path.read_bytes()
    # Studio still starts, and says what is wrong.
    async with open_studio(root) as (client, _):
        assert (await state(client))["state"] == expected
        assert (await client.post("/api/v1/admin/migrate/preview", json={})).status_code in {
            403,
            409,
        }
        assert (await client.get("/api/v1/projects")).status_code == 409
    assert path.read_bytes() == before


@pytest.mark.anyio
async def test_busy(root: Path) -> None:
    current(root)
    async with open_studio(root) as (client, _):
        with closing(sqlite3.connect(database(root), isolation_level=None)) as holder:
            holder.execute("PRAGMA locking_mode=EXCLUSIVE")
            holder.execute("BEGIN IMMEDIATE")
            holder.execute("COMMIT")
            assert (await state(client))["state"] == "busy"
        assert (await state(client))["state"] == "ok"


@pytest.mark.anyio
async def test_a_different_database(root: Path) -> None:
    current(root)
    async with open_studio(root) as (client, _):
        path = database(root)
        remove(path)
        current(root)
        assert (await state(client))["state"] == "different"
        await blocked(client)


async def review(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/admin/migrate/preview", json={})
    assert response.status_code == 200, response.text
    return response.json()


async def confirm(client: httpx.AsyncClient, plan: dict[str, Any]) -> httpx.Response:
    return await client.post(
        "/api/v1/admin/migrate/confirm", json={"id": plan["id"], "target": plan["target"]}
    )


@pytest.mark.anyio
@pytest.mark.parametrize("testing", [False, True])
async def test_update_backs_up_first(root: Path, testing: bool) -> None:
    older(root, testing)
    path = database(root, testing)
    async with open_studio(root, testing=testing) as (client, _):
        assert (await state(client))["state"] == "update"
        await blocked(client)
        before = path.read_bytes()
        plan = await review(client)
        assert [row["Migration"] for row in plan["rows"]] == [str(LAST)]
        assert plan["rows"][0]["Changes"]
        assert path.read_bytes() == before
        assert not (root / "data/backups").exists()

        result = await confirm(client, plan)
        assert result.status_code == 200, result.text
        copy = Path(result.json()["rows"][0]["Backup"])
        assert copy.is_relative_to(root / "data/backups")
        assert applied(copy) == list(range(1, LAST))
        assert applied(path) == list(range(1, LAST + 1))
        assert (await state(client))["state"] == "restart"
        assert (await confirm(client, plan)).status_code == 409


@pytest.mark.anyio
async def test_no_update_without_a_backup(root: Path) -> None:
    older(root)
    async with open_studio(root) as (client, _):
        plan = await review(client)
        (root / "data").mkdir(exist_ok=True)
        (root / "data/backups").write_text("in the way")
        result = await confirm(client, plan)
        assert result.status_code == 409 and "backup failed" in result.json()["detail"]
    assert applied(database(root)) == list(range(1, LAST))


@pytest.mark.anyio
async def test_a_failed_update_changes_nothing(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    older(root)

    def broken(db: sqlite3.Connection, sql: str) -> None:
        db.execute("CREATE TABLE half_done(x)")
        raise sqlite3.OperationalError("disk I/O error")

    async with open_studio(root) as (client, _):
        plan = await review(client)
        monkeypatch.setattr(migrations, "execute_script", broken)
        result = await confirm(client, plan)
        detail = result.json()["detail"]
        assert result.status_code == 409 and "was not applied" in detail
        assert "data/backups/before-update-" in detail
        assert (await state(client))["state"] == "update"
    assert applied(database(root)) == list(range(1, LAST))
    assert len(list((root / "data/backups").glob("*/finthesis.sqlite3"))) == 1


@pytest.mark.anyio
async def test_the_workspace_must_be_free(root: Path) -> None:
    older(root)
    async with open_studio(root) as (client, context):
        plan = await review(client)
        lock = WorkspaceOwnership(context.paths)
        lock.acquire()
        try:
            result = await confirm(client, plan)
        finally:
            lock.release()
        assert result.status_code == 409 and "Nothing was changed" in result.json()["detail"]
    assert not (root / "data/backups").exists()


@pytest.mark.anyio
async def test_sign_in_and_origin_are_required(root: Path) -> None:
    older(root)
    async with open_studio(root, restarter=recovery.Restarter(lambda: None)) as (client, _):
        posts = (
            "/api/v1/recovery/restart",
            "/api/v1/admin/migrate/preview",
            "/api/v1/admin/migrate/confirm",
        )
        for route in posts:
            body: dict[str, object] = {}
            for headers in ({"origin": "https://evil.test"}, {"x-finthesis": "no"}):
                assert (await client.post(route, json=body, headers=headers)).status_code == 403
        client.cookies.clear()
        for route in posts:
            assert (await client.post(route, json={})).status_code == 401
        for route in ("/api/v1/recovery", "/api/v1/recovery/running"):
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
    current(root)
    asked: list[bool] = []
    restarter = recovery.Restarter(lambda: asked.append(True))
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
        assert asked == [True]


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
