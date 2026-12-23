"""Real disposable Studio processes: readiness, reopening and environment isolation."""

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

import pytest

pytest.importorskip("fastapi")

import httpx

from forge.shared.database.migrations import migrate_database
from forge.shared.errors import FinThesisError
from forge.startup.context import build_context
from forge.studio import lifecycle, server
from forge.studio.session import Session, private_directory

# argv[1] is the literal "studio" that identifies a Studio launch.
LAUNCH = """
import asyncio, functools, sys
from contextlib import suppress
from pathlib import Path
from forge.shared.database.migrations import migrate_database
from forge.startup.context import build_context
from forge.studio import server

root, assets = Path(sys.argv[2]), Path(sys.argv[3])
server.ASSETS = assets
server.create_app = functools.partial(server.create_app, assets=assets)
context = build_context(project_root=root, testing=False)
for testing in (False, True):
    migrate_database(project_root=root, testing=testing)
with suppress(KeyboardInterrupt):
    asyncio.run(server.serve(context, port=None, browser=False))
"""

LINK = "Open once (valid for 2 minutes): "


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/index.html").write_text("<!doctype html>")
    return root


def wait_for(condition: Callable[[], bool], timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def launch(root: Path) -> "subprocess.Popen[str]":
    return subprocess.Popen(
        [sys.executable, "-c", LAUNCH, "studio", str(root), str(root.parent / "assets")],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def link(stream: "IO[str] | None") -> str:
    assert stream is not None
    for line in stream:
        if line.startswith(LINK):
            return line.removeprefix(LINK).strip()
    raise AssertionError("Studio printed no sign-in link.")


@pytest.fixture
def studio(checkout: Path) -> "Iterator[tuple[subprocess.Popen[str], str]]":
    process = launch(checkout)
    try:
        yield process, link(process.stdout)
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGCONT)
            process.terminate()
        process.wait(timeout=60)


def sign_in(url: str) -> httpx.Client:
    origin, ticket = url.split("/_start#")
    client = httpx.Client(base_url=origin, headers={"origin": origin, "x-finthesis": "studio"})
    client.post("/_start", data={"access": ticket}, follow_redirects=False)
    return client


def state(root: Path, testing: bool = False) -> str:
    return str(lifecycle.status(root, testing, notebooks=False)["state"])


def test_reopening_returns_a_ticket_for_a_serving_listener(
    checkout: Path, studio: "tuple[subprocess.Popen[str], str]"
) -> None:
    _, first = studio
    second = launch(checkout)
    url = link(second.stdout)
    assert second.wait(timeout=30) == 0
    assert url.split("/_start")[0] == first.split("/_start")[0] and url != first
    assert state(checkout) == "running"


def test_stopping_one_environment_leaves_the_other_serving(
    checkout: Path, studio: "tuple[subprocess.Popen[str], str]"
) -> None:
    process, url = studio
    production = sign_in(url)
    opened = production.post("/api/v1/environment", params={"target": "testing"}, timeout=60)
    testing = sign_in(opened.raise_for_status().json())
    assert state(checkout, testing=True) == "running"

    refused = lifecycle.stop_studio(checkout, False, timeout=10)
    assert refused["stopped"] is False
    assert "also serves testing" in refused["remaining"][0]["reason"]
    assert testing.get("/api/v1/context").is_success

    assert lifecycle.stop_studio(checkout, True, timeout=30)["stopped"] is True
    assert process.poll() is None
    assert production.get("/api/v1/context").is_success
    assert state(checkout) == "running" and state(checkout, testing=True) == "stopped"
    with pytest.raises(httpx.ConnectError):
        testing.get("/api/v1/context")

    # The released environment can be opened again, then everything stopped.
    again = production.post("/api/v1/environment", params={"target": "testing"}, timeout=60)
    assert again.is_success
    report = lifecycle.stop(checkout, False, all_environments=True, timeout=30)
    assert report["stopped"] is True, report["studios"][-1]["remaining"]
    # uvicorn re-raises the signal it handled.
    assert process.wait(timeout=30) == -signal.SIGTERM


def test_a_hung_server_is_not_reported_as_ready(
    checkout: Path, studio: "tuple[subprocess.Popen[str], str]"
) -> None:
    process, url = studio
    port = int(url.split("/_start")[0].rsplit(":", 1)[1])
    assert lifecycle.ready(port)
    process.send_signal(signal.SIGSTOP)
    assert lifecycle.answering(port) and not lifecycle.ready(port)
    assert state(checkout) == "suspended"
    process.send_signal(signal.SIGCONT)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("closing", "reason"), [(True, "shutting down"), (False, "not answering|is stopped")]
)
async def test_a_ticket_is_not_enough_to_reopen(checkout: Path, closing: bool, reason: str) -> None:
    """Refused during shutdown, and when the ticket points at a closed port."""
    context = build_context(project_root=checkout, testing=False)
    migrate_database(project_root=checkout, testing=False)
    folder = private_directory(context)
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        session = Session(unused.getsockname()[1])
    async with server.control(folder, session, b"owner", lambda: closing):
        with pytest.raises(FinThesisError, match=reason):
            await server.reconnect(folder, b"owner", None, context)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("recorded", "cause"), [("another", "Registry mismatch"), (None, "Configuration mismatch")]
)
async def test_a_different_instance_says_why_it_cannot_be_reopened(
    checkout: Path, recorded: str | None, cause: str
) -> None:
    context = build_context(project_root=checkout, testing=False)
    migrate_database(project_root=checkout, testing=False)
    folder = private_directory(context)
    lifecycle.write_record(
        folder,
        pid=os.getpid(),
        port=1,
        environment="production",
        project_root=checkout,
        data_root=context.paths.data_root,
        registry=recorded,
    )
    async with server.control(folder, Session(1), b"owner"):
        with pytest.raises(FinThesisError, match=cause):
            await server.reconnect(folder, b"other", None, context)
