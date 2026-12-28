"""Alpaca on the Data sources page: the person's key, and bar downloads."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable
from datetime import date
from importlib import import_module
from typing import Any, Literal, cast

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from forge.datastore.store import Store
from forge.instruments import alpaca
from forge.lab.discovery.login import Vault, secure
from forge.shared.database.connection import database_environment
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


class AlpacaBars(BaseModel):
    symbol: str
    interval: alpaca.Interval = "1d"
    adjustment: alpaca.Adjustment = "raw"
    start: date
    end: date


class AlpacaJob(BaseModel):
    state: Literal["idle", "running", "done", "failed", "stopped"] = "idle"
    name: str = ""
    bars: int = 0
    message: str = ""


class AlpacaState(BaseModel):
    connected: bool
    # False: the key is forgotten when Studio closes.
    kept: bool
    symbols: int
    job: AlpacaJob


class Alpaca:
    """One key and at most one download at a time."""

    def __init__(
        self,
        context: ApplicationContext,
        *,
        vault: Callable[[], Vault | None] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.context = context
        self.job = AlpacaJob()
        self.transport = transport
        self._open_vault = vault
        self._memory: str | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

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

    def state(self) -> AlpacaState:
        return AlpacaState(
            connected=self.key() is not None,
            kept=self._memory is None and self._vault() is not None,
            symbols=len(alpaca.assets(self.context.paths.data_root)),
            job=self.job,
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
        self.stop()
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

    def start(self, body: AlpacaBars) -> AlpacaJob:
        key = self.key()
        if key is None:
            raise FinThesisError("Add your Alpaca key first.")
        symbol = body.symbol.strip().upper()
        if symbol not in alpaca.assets(self.context.paths.data_root):
            raise FinThesisError("Alpaca's list has no US stock or ETF with this symbol.")
        if body.end < body.start:
            raise FinThesisError("The end date is before the start date.")
        wanted = alpaca.Wanted(symbol, body.interval, body.adjustment, body.start, body.end)
        with self._lock:
            if self.job.state == "running":
                raise FinThesisError("A download is already running.")
            self._stop.clear()
            self.job = AlpacaJob(state="running", name=f"{symbol} {body.interval}")
            self._thread = threading.Thread(target=self._run, args=(wanted, key), daemon=True)
            self._thread.start()
            return self.job.model_copy()

    def _progress(self, bars: int) -> None:
        self.job = self.job.model_copy(update={"bars": bars})
        if self._stop.is_set():
            raise FinThesisError("Stopped.")

    def _run(self, wanted: alpaca.Wanted, key: alpaca.Key) -> None:
        try:
            testing = self.context.testing
            folder = "alpaca-testing" if testing else "alpaca"
            into = self.context.paths.data_root / folder / str(time.time_ns())
            # A thread does not inherit which registry Studio was opened on.
            with database_environment(testing=testing):
                asyncio.run(
                    alpaca.download(
                        wanted,
                        key,
                        into,
                        Store(self.context.paths),
                        settings=self.context.settings.http,
                        transport=self.transport,
                        progress=self._progress,
                    )
                )
            self.job = self.job.model_copy(update={"state": "done"})
        except FinThesisError as error:
            stopped = self._stop.is_set()
            self.job = self.job.model_copy(
                update={
                    "state": "stopped" if stopped else "failed",
                    "message": "" if stopped else str(error)[:400],
                }
            )
        except Exception as error:  # Only its kind: a message could hold anything.
            self.job = self.job.model_copy(
                update={
                    "state": "failed",
                    "message": f"The download failed ({type(error).__name__}).",
                }
            )

    def stop(self) -> AlpacaJob:
        self._stop.set()
        return self.job.model_copy()

    def wait(self) -> None:
        if self._thread:
            self._thread.join(timeout=30)

    def shutdown(self) -> None:
        self.stop()
        self.wait()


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

    @api.post("/download")
    def download(body: AlpacaBars) -> AlpacaJob:
        try:
            return account.start(body)
        except (FinThesisError, OSError, ValueError) as error:
            raise refuse(error) from None

    @api.post("/stop")
    def stop() -> AlpacaJob:
        return account.stop()

    return api
