"""GitHub sign-in against a fake GitHub: no network and no real password store."""

# pyright: reportPrivateUsage=false

import json
import threading
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from forge.lab.discovery import login as module
from forge.lab.discovery.github import GitHub
from forge.lab.discovery.login import EXPIRED, Login
from forge.shared.errors import FinThesisError

TOKEN, REFRESH, DEVICE = "gho_secretAccessToken", "ghr_secretRefresh", "secretDeviceCode"
PENDING: dict[str, Any] = {"error": "authorization_pending"}
GRANT: dict[str, Any] = {"access_token": TOKEN, "token_type": "bearer", "scope": ""}


class Vault:
    def __init__(self) -> None:
        self.value: str | None = None

    def load(self) -> str | None:
        return self.value

    def save(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None


class Hub:
    """github.com and api.github.com, answering from a script."""

    def __init__(self, *answers: dict[str, Any], address: str = "https://github.com/login/device"):
        self.answers = list(answers)
        self.address = address
        self.requests: list[httpx.Request] = []
        self.offline = False
        self.refused = False
        self.redirect = ""
        self.gate = threading.Event()
        self.gate.set()

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.offline:
            raise httpx.ConnectError("offline")
        url = str(request.url)
        if url == module.DEVICE_URL:
            body = {
                "device_code": DEVICE,
                "user_code": "WDJB-MJHT",
                "verification_uri": self.address,
                "expires_in": 900,
                "interval": 5,
            }
            return httpx.Response(200, json=body)
        if url == module.TOKEN_URL:
            assert self.gate.wait(5)
            return httpx.Response(200, json=self.answers.pop(0) if self.answers else PENDING)
        if self.redirect and request.url.path == "/repositories/1":
            return httpx.Response(301, headers={"location": self.redirect})
        signed = "authorization" in request.headers
        if self.refused and signed:
            return httpx.Response(401, json={"message": "Bad credentials"})
        limit = {
            "x-ratelimit-remaining": "29" if signed else "9",
            "x-ratelimit-reset": "9999999999",
        }
        if request.url.path == "/user":
            return httpx.Response(200, json={"login": "reader", "id": 7}, headers=limit)
        return httpx.Response(200, json={"items": [], "total_count": 0}, headers=limit)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)


class Studio:
    def __init__(self, hub: Hub, vault: Vault | None, *, client_id: str = "Iv1.public") -> None:
        self.hub = hub
        self.now = 1000.0
        self.waits: list[float] = []
        self.login = Login(
            client_id=client_id,
            vault=lambda: vault,
            client_factory=hub.client,
            clock=lambda: self.now,
            pause=self.pause,
        )
        self.github = GitHub(hub.client, token=self.login.token, expired=self.login.expired)
        self.login.identify = self.github.user
        self.login.changed = self.github.limits.clear

    def pause(self, cancel: threading.Event, seconds: float) -> bool:
        self.waits.append(seconds)
        self.now += seconds
        return cancel.is_set()

    def sign_in(self) -> None:
        self.login.start()
        assert self.login.thread
        self.login.thread.join(5)


def test_signing_in_waits_slows_down_and_keeps_secrets_out_of_answers() -> None:
    hub, vault = Hub(PENDING, {"error": "slow_down", "interval": 10}, GRANT), Vault()
    studio = Studio(hub, vault)
    hub.gate.clear()
    waiting = studio.login.start()
    assert waiting.state == "waiting" and waiting.user_code == "WDJB-MJHT"
    assert DEVICE not in waiting.model_dump_json()
    assert studio.login.start().user_code == waiting.user_code  # One sign-in at a time.
    hub.gate.set()
    assert studio.login.thread
    studio.login.thread.join(5)
    status = studio.login.status()
    assert status.state == "connected" and status.username == "reader" and status.persistent
    assert studio.waits == [5, 5, 10]
    assert TOKEN not in status.model_dump_json()
    assert [str(r.url) for r in hub.requests].count(module.DEVICE_URL) == 1
    # No scope is ever asked for.
    assert set(parse_qs(hub.requests[0].content.decode())) == {"client_id"}
    # A restarted Studio finds the login in the password store.
    assert Studio(Hub(), vault).login.status().username == "reader"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("expired_token", "expired"),
        ("access_denied", "declined"),
        ("device_flow_disabled", "refused"),
    ],
)
def test_a_sign_in_that_ends_without_a_login(answer: str, message: str) -> None:
    studio = Studio(Hub({"error": answer}), Vault())
    studio.sign_in()
    status = studio.login.status()
    assert status.state == "signed_out" and message in status.message


def test_an_unanswered_code_runs_out() -> None:
    studio = Studio(Hub(), Vault())
    studio.sign_in()
    assert "code expired" in studio.login.status().message
    assert sum(studio.waits) <= 905


def test_cancel_stores_nothing() -> None:
    hub, vault = Hub(GRANT), Vault()
    hub.gate.clear()
    studio = Studio(hub, vault)
    studio.login.start()
    studio.login.cancel()
    hub.gate.set()
    assert studio.login.thread
    studio.login.thread.join(5)
    assert studio.login.status().state == "signed_out" and vault.value is None


def test_offline_and_a_wrong_address_refuse_to_start() -> None:
    hub = Hub()
    hub.offline = True
    with pytest.raises(FinThesisError, match="cannot be reached"):
        Studio(hub, Vault()).login.start()
    for address in ("http://github.com/login/device", "https://github.com.evil.test/x"):
        with pytest.raises(FinThesisError, match="unexpected"):
            Studio(Hub(address=address), Vault()).login.start()


def test_without_a_secure_store_the_login_lasts_until_studio_closes() -> None:
    studio = Studio(Hub(GRANT), None)
    studio.sign_in()
    status = studio.login.status()
    assert status.state == "connected" and not status.persistent


def test_only_system_password_stores_are_accepted() -> None:
    class Plain:
        pass

    Plain.__module__ = "keyrings.alt.file"
    assert module.secure(Plain()) is None


def test_without_a_client_id_everything_works_signed_out() -> None:
    def never() -> Vault:
        raise AssertionError("The password store is not opened.")

    hub = Hub()
    login = Login(client_id="", vault=never, client_factory=hub.client)
    assert not login.status().available and login.token() is None
    with pytest.raises(FinThesisError):
        login.start()
    GitHub(hub.client, token=login.token).search("x")
    assert "authorization" not in hub.requests[-1].headers


def test_the_token_goes_only_to_the_api(tmp_path: Path) -> None:
    hub = Hub(GRANT)
    studio = Studio(hub, Vault())
    studio.sign_in()
    studio.github.search("x")
    assert hub.requests[-1].headers["authorization"] == "Bearer " + TOKEN
    studio.github.avatar(7)
    assert "authorization" not in hub.requests[-1].headers
    hub.redirect = "https://elsewhere.test/"
    with pytest.raises(FinThesisError) as refused:
        studio.github.repository(1)
    assert TOKEN not in str(refused.value)
    for request in hub.requests:
        if "authorization" in request.headers:
            assert request.url.host == "api.github.com"


def test_a_refused_login_is_removed_and_the_request_still_answers() -> None:
    hub, vault = Hub(GRANT), Vault()
    studio = Studio(hub, vault)
    studio.sign_in()
    studio.github.search("x")
    assert studio.github.limits["search"][0] == 29
    hub.refused = True
    assert studio.github.search("y").total == 0
    assert studio.login.status().message == EXPIRED and vault.value is None
    assert studio.github.limits["search"][0] == 9


def test_a_rate_limit_does_not_sign_out() -> None:
    hub = Hub(GRANT)
    studio = Studio(hub, Vault())
    studio.sign_in()

    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, headers={"retry-after": "60"})

    github = GitHub(
        lambda: httpx.Client(transport=httpx.MockTransport(limited)),
        token=studio.login.token,
        expired=studio.login.expired,
    )
    with pytest.raises(Exception, match="(?i)limit"):
        github.search("x")
    assert studio.login.status().state == "connected"


def test_an_expiring_token_is_renewed() -> None:
    first = {**GRANT, "expires_in": 28800, "refresh_token": REFRESH}
    second = {**first, "access_token": "gho_second"}
    hub, vault = Hub(first, second, {"error": "bad_refresh_token"}), Vault()
    studio = Studio(hub, vault)
    studio.sign_in()
    assert studio.login.token() == TOKEN
    studio.now += 28800
    assert studio.login.token() == "gho_second"
    assert json.loads(vault.value or "")["username"] == "reader"
    studio.now += 28800
    assert studio.login.token() is None and studio.login.status().message == EXPIRED
    assert REFRESH not in studio.login.status().model_dump_json()


def test_a_running_refresh_keeps_the_login_it_started_with() -> None:
    hub = Hub(GRANT)
    studio = Studio(hub, Vault())
    studio.sign_in()
    with studio.github.pinned():
        studio.login.disconnect()
        assert studio.github.authenticated()
        studio.github.search("x")
        assert hub.requests[-1].headers["authorization"] == "Bearer " + TOKEN
    assert not studio.github.authenticated()
    assert studio.login.status().state == "signed_out"
