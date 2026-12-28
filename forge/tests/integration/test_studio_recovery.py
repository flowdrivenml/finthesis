"""Every registry state on temporary files, the reviewed update and the restart."""

# pyright: reportPrivateUsage=false

import json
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
from forge.studio import database_setup, lab, recovery
from forge.studio.session import Session, shared_directory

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


async def state(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get("/api/v1/recovery")
    response.raise_for_status()
    return response.json()


async def blocked(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/projects")
    assert response.status_code == 409 and "Registry unavailable" in response.json()["detail"]


async def setup(client: httpx.AsyncClient, action: str = "automatic") -> dict[str, Any]:
    response = await client.post("/api/v1/recovery/setup", json={"action": action})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.anyio
@pytest.mark.parametrize("testing", [False, True])
@pytest.mark.parametrize("empty", [False, True])
async def test_first_start_creates_it(root: Path, testing: bool, empty: bool) -> None:
    path = database(root, testing)
    if empty:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    async with open_studio(root, testing=testing) as (client, _):
        found = await state(client)
        assert found["state"] == "missing" and found["automatic"]
        # Looking changes nothing. Setting up is its own request.
        assert (path.read_bytes() == b"") if empty else not path.exists()
        assert (await setup(client))["state"] == "restart"
    assert applied(path) == list(range(1, LAST + 1))


def test_studio_starting_creates_it(root: Path) -> None:
    context = build_context(project_root=root, testing=False)
    recovery.prepare(context)
    assert applied(database(root)) == list(range(1, LAST + 1))
    assert recovery.health(context, studio.registry(context)).state == "ok"


def test_two_starts_make_one_database(root: Path) -> None:
    start = (
        "import sys; from pathlib import Path\n"
        "from forge.shared.database import connection\n"
        "from forge.startup.context import build_context\n"
        "from forge.studio import app, recovery\n"
        "connection.registry_directory = lambda _: Path(sys.argv[2])\n"
        "context = build_context(project_root=Path(sys.argv[1]), testing=False)\n"
        "recovery.prepare(context)\n"
        "print(app.registry(context))\n"
    )
    folder = database(root).parent
    command = [sys.executable, "-c", start, str(root), str(folder)]
    started = [subprocess.Popen(command, stdout=subprocess.PIPE, text=True) for _ in range(4)]
    identities = {process.communicate(timeout=60)[0].strip() for process in started}
    assert len(identities) == 1 and identities != {"None"}
    assert [p.name for p in folder.glob("finthesis.sqlite3*") if p.suffix == ".sqlite3"] == [
        "finthesis.sqlite3"
    ]


def manifest(folder: Path, content: str = "{}") -> Path:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(content)
    return folder


def backup_file(root: Path, testing: bool) -> Path:
    current(root, testing)
    target = root / "data/backups/kept" / database(root, testing).name
    target.parent.mkdir(parents=True)
    with closing(open_database(database(root, testing))) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    shutil.copyfile(database(root, testing), target)
    remove(database(root, testing))
    return target


@pytest.mark.anyio
@pytest.mark.parametrize(
    "sign", ["dataset", "backup", "wal", "shm", "seen", "pin", "run", "other file"]
)
async def test_earlier_data_stops_automatic_creation(root: Path, sign: str) -> None:
    path = database(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    context = build_context(project_root=root, testing=False)
    if sign == "dataset":
        manifest(root / "data/datasets/normalized/7")
    elif sign == "backup":
        backup_file(root, testing=False)
    elif sign in ("wal", "shm"):
        Path(f"{path}-{sign}").write_bytes(b"left behind")  # noqa: ASYNC240
    elif sign == "seen":
        database_setup.remember(context, "11111111-1111-1111-1111-111111111111")
    elif sign == "pin":
        pins = {"pins": [{"registry": "production:abc"}]}
        (shared_directory(context) / "layout.json").write_text(json.dumps(pins))
    elif sign == "run":
        manifest(root / "data/runs/1", '{"registry_id": "abc", "environment": "production"}')
    else:
        (path.parent / "finthesis.sqlite3.old").write_bytes(b"older")
    before = {p: p.read_bytes() for p in (root / "data").rglob("*") if p.is_file()}
    async with open_studio(root) as (client, _):
        found = await state(client)
        assert found["state"] == "earlier" and found["found"] and not found["automatic"]
        assert (await setup(client))["state"] == "earlier"
        assert not path.exists()
        leftovers = sign in ("wal", "shm")
        assert found["can_start_new"] is not leftovers
        new = await setup(client, "new")
        assert new["state"] == ("earlier" if leftovers else "restart")
    assert path.exists() is not leftovers
    # The older files are exactly as they were.
    assert all(p.read_bytes() == content for p, content in before.items())


@pytest.mark.anyio
@pytest.mark.parametrize("sign", ["test datasets", "testing backup", "testing run", "listed"])
async def test_the_other_environment_does_not_count(
    root: Path, monkeypatch: pytest.MonkeyPatch, sign: str
) -> None:
    if sign == "test datasets":
        manifest(root / "data/tests/historical/normalize/1")
    elif sign == "testing backup":
        backup_file(root, testing=True)
    elif sign == "testing run":
        manifest(root / "data/runs/1", '{"registry_id": "abc", "environment": "testing"}')
    else:
        current(root, testing=True)
        folder = manifest(root / "data/datasets/normalized/7")

        def listed(context: ApplicationContext) -> list[Path]:
            return [folder]

        monkeypatch.setattr(database_setup, "_registered_elsewhere", listed)
    async with open_studio(root) as (client, _):
        assert (await state(client))["state"] == "missing"


@pytest.mark.anyio
@pytest.mark.parametrize("problem", ["permission", "drive", "link"])
async def test_an_unreachable_database_is_not_a_missing_one(root: Path, problem: str) -> None:
    locked = database(root).parent
    if problem == "permission":
        locked.mkdir(parents=True, exist_ok=True)
        locked.chmod(0o000)
    elif problem == "drive":
        settings = root / "data/.config/forge"
        settings.mkdir(parents=True)
        (settings / "finthesis.toml").write_text(
            f'[storage]\ndata_root = "{root.parent / "unplugged"}"\n'
        )
    else:
        (root / "data").symlink_to(root.parent / "unplugged")
    try:
        context = build_context(project_root=root, testing=False)
        recovery.prepare(context)
        found = recovery.health(context, None)
        assert found.state == "unreachable" and not found.automatic, found
        assert not (root.parent / "unplugged").exists()
    finally:
        if problem == "permission":
            locked.chmod(0o700)
            assert not database(root).exists()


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
        # My data has a registry of its own, and stays open.
        assert (await client.get("/api/v1/my-data")).status_code == 200
        assert (await client.get("/api/v1/my-data/notebooks")).json() == []
        assert (await client.get("/api/v1/my-data/older")).json() is False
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


@pytest.mark.anyio
async def test_starting_new_while_studio_is_open(root: Path) -> None:
    current(root)
    async with open_studio(root) as (client, _):
        assert (await state(client))["state"] == "ok"
        remove(database(root))
        assert (await state(client))["state"] == "earlier"
        assert (await setup(client, "new"))["state"] == "restart"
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
@pytest.mark.parametrize("testing", [False, True])
async def test_waiting_updates_are_applied_after_a_backup(root: Path, testing: bool) -> None:
    older(root, testing)
    async with open_studio(root, testing=testing) as (client, context):
        found = await state(client)
        assert found["state"] == "update" and found["automatic"]
        assert (await setup(client))["state"] == "restart"
        told = recovery.notice(context)
        copy = Path(told.rsplit(" is in ", 1)[1])
        assert applied(copy) == list(range(1, LAST))
    assert applied(database(root, testing)) == list(range(1, LAST + 1))


@pytest.mark.anyio
@pytest.mark.parametrize("fails", ["backup", "update"])
async def test_a_failed_automatic_update_stops(
    root: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    older(root)

    def broken(db: sqlite3.Connection, sql: str) -> None:
        db.execute("CREATE TABLE half_done(x)")
        raise sqlite3.OperationalError("disk I/O error")

    async with open_studio(root) as (client, _):
        if fails == "backup":
            (root / "data").mkdir(exist_ok=True)
            (root / "data/backups").write_text("in the way")
        else:
            monkeypatch.setattr(migrations, "execute_script", broken)
        found = await setup(client)
        assert found["state"] == "update" and not found["automatic"]
        assert ("backup failed" if fails == "backup" else "was not applied") in found["detail"]
        # It is not tried again until asked.
        copies = list((root / "data/backups").glob("*")) if fails == "update" else []
        await setup(client)
        assert copies == (list((root / "data/backups").glob("*")) if fails == "update" else [])
        await blocked(client)
    assert applied(database(root)) == list(range(1, LAST))


@pytest.mark.anyio
@pytest.mark.parametrize("user", ["notebook", "job", "connection", "workspace"])
async def test_no_update_while_the_database_is_in_use(
    root: Path, monkeypatch: pytest.MonkeyPatch, user: str
) -> None:
    older(root)
    restarter = recovery.Restarter(lambda automatic: None)
    notebooks = [Notebook(closes=True)] if user == "notebook" else []

    def owned(context: ApplicationContext) -> list[Notebook]:
        return notebooks

    monkeypatch.setattr(lab, "owned", owned)
    async with open_studio(root, restarter=restarter) as (client, context):
        if user == "job":
            restarter.work[-1] = recovery.Work(context, lambda: ["A data download"])
        holder = sqlite3.connect(database(root), isolation_level=None)
        lock = WorkspaceOwnership(context.paths)
        if user == "connection":
            holder.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        if user == "workspace":
            lock.acquire()
        found = await setup(client)
        assert found["state"] == "update" and not found["automatic"], found
        assert not (root / "data/backups").exists()
        assert applied(database(root)) == list(range(1, LAST))
        holder.close()
        lock.release()
        notebooks.clear()
        restarter.work[-1] = recovery.Work(context, list)
        assert (await setup(client, "retry"))["state"] == "restart"


@pytest.mark.anyio
async def test_sign_in_and_origin_are_required(root: Path) -> None:
    older(root)
    async with open_studio(root, restarter=recovery.Restarter(lambda automatic: None)) as (
        client,
        _,
    ):
        posts = (
            "/api/v1/recovery/restart",
            "/api/v1/recovery/setup",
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
    current(root)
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
