"""Studio's sign-in routes: protected like every change, and free of secrets."""

# pyright: reportPrivateUsage=false

import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from forge.lab.discovery import Discovery
from forge.lab.discovery.login import Login
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context
from forge.studio import app as studio
from forge.studio.session import Session
from forge.tests.unit.lab.test_github_login import DEVICE, GRANT, REFRESH, TOKEN, Hub, Vault

GRANTED = {**GRANT, "refresh_token": REFRESH, "expires_in": 28800}


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    for name in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name))
    yield root


def written(folder: Path) -> bytes:
    return b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


@pytest.mark.anyio
async def test_sign_in_routes(
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hub, vault = Hub(GRANTED), Vault()
    login = Login(
        client_id="Iv1.public",
        vault=lambda: vault,
        client_factory=hub.client,
        pause=lambda cancel, _: cancel.is_set(),
    )

    def catalogue(paths: ProjectPaths) -> Discovery:
        return Discovery(paths, login=login)

    monkeypatch.setattr(studio, "Discovery", catalogue)
    monkeypatch.setattr("forge.lab.discovery.github.GitHub._new_client", staticmethod(hub.client))
    session = Session(8123)
    app = studio.create_app(
        build_context(project_root=workspace, testing=True), session, browser=False
    )
    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin,
        cookies={session.cookie: session._session},
    ) as client:
        ours = {"origin": session.origin, "x-finthesis": "studio"}
        theirs = {"origin": "https://evil.test", "x-finthesis": "studio"}
        route = "/api/v1/discover/login"
        for action in ("start", "cancel", "disconnect"):
            assert (await client.post(f"{route}/{action}", headers=theirs)).status_code == 403
        assert not hub.requests
        answers = [(await client.post(route + "/start", headers=ours)).text]
        assert login.thread
        login.thread.join(5)
        answers.append((await client.get(route)).text)
        assert '"connected"' in answers[-1] and "reader" in answers[-1]
        answers.append((await client.get("/api/v1/discover")).text)
        assert (await client.post(route + "/disconnect", headers=theirs)).status_code == 403
        assert vault.value
        answers.append((await client.post(route + "/disconnect", headers=ours)).text)
        assert vault.value is None and '"signed_out"' in answers[-1]
    stored = written(tmp_path)
    for secret in (TOKEN, REFRESH, DEVICE):
        assert secret not in "".join(answers)
        assert secret not in caplog.text
        assert secret.encode() not in stored


def test_the_header_asks_github_nothing(workspace: Path) -> None:
    hub, vault = Hub(GRANTED), Vault()
    saved = '{"access": "' + TOKEN + '", "username": "reader", "user_id": 7}'
    vault.value = saved
    login = Login(client_id="Iv1.public", vault=lambda: vault, client_factory=hub.client)
    catalogue = Discovery(ProjectPaths.resolve(root=workspace), login=login)
    assert catalogue.login_status().state == "connected"
    assert catalogue.login_avatar() is None
    assert not hub.requests
    assert vault.value == saved
