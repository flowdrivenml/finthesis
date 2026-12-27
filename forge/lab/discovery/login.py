"""Optional, read-only GitHub sign-in with OAuth's device flow.

No scopes are requested, so the login reads public data only. Tokens and the
device code stay in this process and the system's password store: they are never
returned, logged or written to a file or database.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from importlib import import_module
from typing import Any, Literal, Protocol, cast
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from forge.shared.errors import FinThesisError

# The public identifier of FinThesis's GitHub OAuth app, with device flow enabled.
# Empty hides the login. Forks can set FINTHESIS_GITHUB_CLIENT_ID instead.
CLIENT_ID = "Ov23liks2uKo349aE3gM"

DEVICE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
SERVICE = "finthesis-github"
EXPIRED = "GitHub login expired. Connect again to use higher limits."
MEMORY_ONLY = "You'll stay signed in until Studio closes."
_SECURE = {
    "keyring.backends.SecretService",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
    "keyring.backends.macOS",
    "keyring.backends.Windows",
}


class Vault(Protocol):
    def load(self) -> str | None: ...
    def save(self, value: str) -> None: ...
    def delete(self) -> None: ...


class _SystemVault:
    def __init__(self, backend: Any) -> None:
        self._backend = backend

    def load(self) -> str | None:
        return cast("str | None", self._backend.get_password(SERVICE, "account"))

    def save(self, value: str) -> None:
        self._backend.set_password(SERVICE, "account", value)

    def delete(self) -> None:
        self._backend.delete_password(SERVICE, "account")


def secure(backend: Any) -> Any | None:
    """The first system password store in ``backend``, never a plain-text fallback."""
    for candidate in getattr(backend, "backends", [backend]):
        if type(candidate).__module__ in _SECURE:
            return candidate
    return None


def system_vault() -> Vault | None:
    try:
        keyring: Any = import_module("keyring")
        found = secure(keyring.get_keyring())
    except Exception:  # A broken desktop service must not break Discover.
        return None
    return _SystemVault(found) if found else None


@dataclass
class _Account:
    access: str = field(repr=False)
    refresh: str = field(default="", repr=False)
    expires_at: float = 0.0
    username: str = ""
    user_id: int = 0


class LoginStatus(BaseModel):
    available: bool
    state: Literal["signed_out", "waiting", "connected"] = "signed_out"
    message: str = ""
    username: str = ""
    user_code: str = ""
    verification_uri: str = ""
    expires_at: float | None = None
    # False when the login is forgotten as Studio closes.
    persistent: bool = True
    search_remaining: int | None = None
    core_remaining: int | None = None
    revoke_url: str = ""


class Login:
    def __init__(
        self,
        *,
        client_id: str | None = None,
        vault: Callable[[], Vault | None] = system_vault,
        client_factory: Callable[[], httpx.Client] | None = None,
        clock: Callable[[], float] = time.time,
        pause: Callable[[threading.Event, float], bool] = threading.Event.wait,
    ) -> None:
        self.client_id = (
            os.getenv("FINTHESIS_GITHUB_CLIENT_ID", CLIENT_ID) if client_id is None else client_id
        ).strip()
        self._open_vault = vault
        self._factory = client_factory or self._new_client
        self._clock = clock
        self._pause = pause
        # Set by the catalogue: who a token belongs to, and what to forget on change.
        self.identify: Callable[[str], tuple[str, int]] = lambda _: ("", 0)
        self.changed: Callable[[], None] = lambda: None
        self._lock = threading.RLock()
        self._vault: Vault | None = None
        self._loaded = False
        self._account: _Account | None = None
        self._message = ""
        self._cancel: threading.Event | None = None
        self._code = ("", "", 0.0)
        self.thread: threading.Thread | None = None

    @staticmethod
    def _new_client() -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(15, connect=5),
            follow_redirects=False,
            headers={"User-Agent": "FinThesis-Studio-Discover", "Accept": "application/json"},
        )

    @property
    def available(self) -> bool:
        return bool(self.client_id)

    def _post(self, url: str, values: dict[str, str]) -> dict[str, Any]:
        with self._factory() as client:
            response = client.post(url, data={"client_id": self.client_id, **values})
        answer = response.json()
        if response.status_code != 200 or not isinstance(answer, dict):
            raise ValueError("unexpected answer")
        return cast("dict[str, Any]", answer)

    # The stored login

    def _load(self) -> _Account | None:
        if not self.available:
            return None
        if not self._loaded:
            self._loaded = True
            self._vault = self._open_vault()
            try:
                saved = self._vault.load() if self._vault else None
                self._account = _Account(**json.loads(saved)) if saved else None
            except Exception:  # A locked or damaged store means signed out.
                self._account = None
        return self._account

    def _keep(self, account: _Account) -> None:
        self._account = account
        if self._vault:
            try:
                self._vault.save(json.dumps(asdict(account)))
            except Exception:
                self._vault = None

    def _forget(self) -> None:
        self._account = None
        if self._vault:
            try:
                self._vault.delete()
            except Exception:  # Nothing was stored.
                pass

    def _granted(self, answer: dict[str, Any]) -> _Account | None:
        access = answer.get("access_token")
        if not isinstance(access, str) or not access:
            return None
        refresh, lasts = answer.get("refresh_token"), answer.get("expires_in")
        return _Account(
            access,
            refresh if isinstance(refresh, str) else "",
            self._clock() + lasts if isinstance(lasts, int) else 0.0,
        )

    def token(self) -> str | None:
        with self._lock:
            account = self._load()
            if not account:
                return None
            if account.expires_at and self._clock() > account.expires_at - 60:
                return self._renew(account)
            return account.access

    def _renew(self, account: _Account) -> str | None:
        try:
            answer = self._post(
                TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": account.refresh}
            )
        except (httpx.HTTPError, ValueError):
            return account.access  # Offline: try again with the next request.
        renewed = self._granted(answer)
        if not renewed:
            self.expired(account.access)
            return None
        renewed.username, renewed.user_id = account.username, account.user_id
        self._keep(renewed)
        return renewed.access

    def expired(self, token: str) -> None:
        """GitHub refused this token."""
        with self._lock:
            if not self._account or self._account.access != token:
                return
            self._forget()
            self._message = EXPIRED
        self.changed()

    # Signing in

    def start(self) -> LoginStatus:
        with self._lock:
            if not self.available:
                raise FinThesisError("GitHub login is not set up in this build.")
            if self._cancel or self._load():
                return self.status()
            try:
                answer = self._post(DEVICE_URL, {})
                device = str(answer["device_code"])
                code = str(answer["user_code"])
                address = str(answer["verification_uri"])
                lasts = int(answer["expires_in"])
                interval = max(1, int(answer.get("interval", 5)))
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise FinThesisError("GitHub cannot be reached for sign-in. Try again.") from None
            parsed = urlsplit(address)
            if parsed.scheme != "https" or parsed.netloc != "github.com":
                raise FinThesisError("GitHub gave an unexpected sign-in address.")
            self._message = ""
            cancel = self._cancel = threading.Event()
            self._code = (code, address, self._clock() + lasts)
            self.thread = threading.Thread(
                target=self._poll,
                args=(device, interval, cancel),
                name="finthesis-github-login",
                daemon=True,
            )
            self.thread.start()
            return self.status()

    def _poll(self, device: str, interval: int, cancel: threading.Event) -> None:
        message = "The code expired. Connect again for a new one."
        deadline = self._code[2]
        while not self._pause(cancel, interval) and self._clock() < deadline:
            try:
                answer = self._post(
                    TOKEN_URL,
                    {
                        "device_code": device,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    },
                )
            except (httpx.HTTPError, ValueError):
                continue
            if account := self._granted(answer):
                self._finish(cancel, account)
                return
            error = answer.get("error")
            if error == "slow_down":
                stated = answer.get("interval")
                interval = stated if isinstance(stated, int) else interval + 5
            elif error != "authorization_pending":
                if error == "access_denied":
                    message = "Sign-in was declined on GitHub."
                elif error != "expired_token":
                    message = "GitHub refused the sign-in."
                break
        with self._lock:
            if self._cancel is cancel:
                self._cancel, self._message = None, message

    def _finish(self, cancel: threading.Event, account: _Account) -> None:
        try:
            account.username, account.user_id = self.identify(account.access)
        except FinThesisError:
            account.username = ""
        with self._lock:
            # Cancelled while GitHub was answering: keep nothing.
            if self._cancel is not cancel or cancel.is_set():
                return
            self._cancel = None
            self._keep(account)
        self.changed()

    def cancel(self) -> None:
        with self._lock:
            if self._cancel:
                self._cancel.set()
                self._cancel, self._message = None, ""

    def disconnect(self) -> None:
        """Delete the local login. Only GitHub's settings can revoke it there."""
        with self._lock:
            self.cancel()
            self._load()
            self._forget()
            self._message = ""
        self.changed()

    def close(self) -> None:
        self.cancel()
        if self.thread:
            self.thread.join(5)

    @property
    def user_id(self) -> int:
        with self._lock:
            account = self._load()
            return account.user_id if account else 0

    def status(self) -> LoginStatus:
        with self._lock:
            if not self.available:
                return LoginStatus(available=False)
            account = self._load()
            status = LoginStatus(
                available=True,
                message=self._message,
                persistent=self._vault is not None,
                revoke_url=f"https://github.com/settings/connections/applications/{self.client_id}",
            )
            if self._cancel:
                status.state = "waiting"
                status.user_code, status.verification_uri, status.expires_at = self._code
            elif account:
                status.state = "connected"
                status.username = account.username
            return status
