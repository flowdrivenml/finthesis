"""The person's own Alpaca key, under Sources and keys. FinThesis has none of its own."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from importlib import import_module
from typing import Any, cast

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from forge.instruments import alpaca
from forge.lab.discovery.login import Vault, secure
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

_SERVICE = "finthesis-alpaca"
_PART = re.compile(r"[A-Za-z0-9/+=_-]{8,128}")


class _Keyring:
    def __init__(self, backend: Any) -> None:
        self._backend = backend

    def load(self) -> str | None:
        return cast("str | None", self._backend.get_password(_SERVICE, "account"))

    def save(self, value: str) -> None:
        self._backend.set_password(_SERVICE, "account", value)

    def delete(self) -> None:
        self._backend.delete_password(_SERVICE, "account")


def system_vault() -> Vault | None:
    """The system's password store, as for the GitHub sign-in. Never a plain file."""
    try:
        keyring: Any = import_module("keyring")
        found = secure(keyring.get_keyring())
    except Exception:  # A broken desktop service must not break the page.
        return None
    return _Keyring(found) if found else None


class AlpacaKey(BaseModel):
    # No limits here: a rejected value must never come back in an error.
    key: str
    secret: str


class AlpacaState(BaseModel):
    connected: bool
    # False: the key is forgotten when Studio closes.
    kept: bool
    symbols: int


class Alpaca:
    """The one key. Downloads are Get data's."""

    def __init__(
        self,
        context: ApplicationContext,
        *,
        vault: Callable[[], Vault | None] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.context = context
        self.transport = transport
        self._open_vault = vault
        self._memory: str | None = None
        # Told when the key is removed, so that downloads using it stop.
        self.removed: Callable[[], None] = lambda: None

    def _vault(self) -> Vault | None:
        return (self._open_vault or system_vault)()

    def key(self) -> alpaca.Key | None:
        stored = self._memory
        if stored is None and (vault := self._vault()) is not None:
            try:
                stored = vault.load()
            except Exception:
                stored = None
        if not stored:
            return None
        parts = json.loads(stored)
        return alpaca.Key(parts[0], parts[1])

    def refused(self) -> bool:
        """Whether a key is saved that Alpaca no longer takes."""
        key = self.key()
        return key is not None and key in alpaca.REFUSED

    def state(self) -> AlpacaState:
        return AlpacaState(
            connected=self.key() is not None and not self.refused(),
            kept=self._memory is None and self._vault() is not None,
            symbols=len(alpaca.assets(self.context.paths.data_root)),
        )

    async def save(self, key: str, secret: str) -> None:
        """Keeps the key only once Alpaca has accepted it."""
        key, secret = key.strip(), secret.strip()
        if not (_PART.fullmatch(key) and _PART.fullmatch(secret)):
            raise FinThesisError("That does not look like an Alpaca key. Copy both parts again.")
        await alpaca.fetch_assets(
            self.context.paths.data_root,
            alpaca.Key(key, secret),
            settings=self.context.settings.http,
            transport=self.transport,
        )
        value = json.dumps([key, secret])
        vault = self._vault()
        self._memory = None
        if vault is None:
            self._memory = value
            return
        try:
            vault.save(value)
        except Exception:
            self._memory = value

    def remove(self) -> None:
        self.removed()
        self._memory = None
        if (vault := self._vault()) is not None:
            try:
                if vault.load() is not None:
                    vault.delete()
            except Exception:
                raise FinThesisError(
                    "The system's password store did not remove the key. Unlock it and try again."
                ) from None
        alpaca.assets_file(self.context.paths.data_root).unlink(missing_ok=True)


def router(account: Alpaca) -> APIRouter:
    api = APIRouter(prefix="/alpaca")

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(409, str(error))

    @api.get("")
    def state() -> AlpacaState:
        return account.state()

    @api.post("/key")
    async def save(body: AlpacaKey) -> AlpacaState:
        try:
            await account.save(body.key, body.secret)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None
        return account.state()

    @api.post("/key/remove")
    def remove() -> AlpacaState:
        try:
            account.remove()
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None
        return account.state()

    return api
