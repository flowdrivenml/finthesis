"""The Connect page: everything that needs a key or an account, in one place.

A pasted text is looked at here first. Only what looks like the source's key is
sent, with one free request, and only a key the source accepted is saved.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from forge.getdata import keycheck, openbb_keys
from forge.getdata.jobs import Queue
from forge.getdata.more import SOURCES, rules
from forge.getdata.more.base import Rules
from forge.shared.errors import FinThesisError
from forge.shared.switched_off import is_off
from forge.studio.alpaca import Alpaca, system_vault
from forge.studio.data_sources import FILE as SOURCE_LIST

FILE = Path(__file__).with_name("connect.toml")
_ALPACA_ID = re.compile(r"(?:PK|AK|CK)[A-Z0-9]{14,30}")
_PART = re.compile(r"[A-Za-z0-9/+]{16,64}")
_LONGEST = 600


class ConnectFact(BaseModel):
    """One source as the file describes it."""

    id: str
    name: str
    gives: str
    tag: str
    good: str
    need: str
    warn: bool = False
    one: str = ""
    two: str = ""
    three: str = ""
    signup: str = ""
    keys: str = ""
    offer: str = ""
    limit: str = ""
    domain: str
    pattern: str = ""
    research: str = ""
    about: str = ""
    openbb: str = ""
    rules_only: bool = False


class ConnectSource(ConnectFact):
    connected: bool = False
    # False: the key is forgotten when Studio closes.
    kept: bool = True
    # A key is saved that the source no longer accepts.
    refused: bool = False
    # What is said while only one of two parts is here.
    part: str = ""
    rules: Rules | None = None
    accepted: date | None = None


class ConnectPage(BaseModel):
    checked: date
    # Crypto sources that work today without any key or payment.
    free: int
    store: bool
    sources: list[ConnectSource]


class ConnectText(BaseModel):
    # No limits here: a rejected value must never come back in an error.
    text: str


def facts() -> tuple[date, list[ConnectFact]]:
    found = tomllib.loads(FILE.read_text(encoding="utf-8"))
    return found["checked"], [ConnectFact.model_validate(s) for s in found["source"]]


def free_crypto() -> int:
    """Counted from the real list, so the line stays true."""
    listed = cast("dict[str, Any]", json.loads(SOURCE_LIST.read_bytes()))
    return sum(
        not is_off(source["id"])
        and source["access"] == "free"
        and source["id"] != "kalshi"
        and any(d["status"] == "works" for d in source["data"])
        for source in listed["sources"]
    )


class Connect:
    def __init__(
        self,
        downloads: Queue,
        brokerage: Alpaca,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        store: Callable[[], bool] = lambda: system_vault() is not None,
    ) -> None:
        self.downloads = downloads
        self.brokerage = brokerage
        self.transport = transport
        self.store = store
        # The first half of an Alpaca key, until the other one is pasted.
        self._half: dict[str, str] = {}

    def fact(self, id: str) -> ConnectFact:
        for found in facts()[1]:
            if found.id == id:
                return found
        raise HTTPException(404, "There is no such source.")

    def source(self, fact: ConnectFact) -> ConnectSource:
        found = ConnectSource(**fact.model_dump())
        if fact.id in SOURCES and (read := SOURCES[fact.id].INFO.rules):
            found.rules = read
            said = rules.accepted(self.downloads.data_root / self.downloads.folder, read)
            found.accepted = date.fromisoformat(said.date) if said else None
        if fact.rules_only:
            found.connected = found.accepted is not None
        elif fact.openbb:
            found.connected = openbb_keys.has(fact.openbb)
        elif fact.id == "alpaca":
            state = self.brokerage.state()
            found.connected, found.kept = state.connected, state.kept
            if not found.connected and self._half:
                found.part = self._missing()
            elif self.brokerage.refused():
                found.refused = True
                found.part = (
                    "Alpaca no longer accepts the saved key. Make new keys and paste both parts."
                )
        else:
            found.connected = self.downloads.keys.get(fact.id) is not None
            found.kept = self.downloads.keys.kept(fact.id)
        return found

    def page(self) -> ConnectPage:
        checked, listed = facts()
        return ConnectPage(
            checked=checked,
            free=free_crypto(),
            store=self.store(),
            sources=[self.source(f) for f in listed],
        )

    def _missing(self) -> str:
        have, want = ("key ID", "secret key") if "id" in self._half else ("secret key", "key ID")
        return f"We have the {have}. Now copy the {want} and paste again."

    async def paste(self, id: str, text: str) -> ConnectSource:
        fact = self.fact(id)
        if fact.rules_only:
            raise HTTPException(404, "This source takes no key.")
        text = text.strip()
        if not text:
            raise FinThesisError("There is nothing to paste. Copy the key first.")
        if fact.id == "alpaca":
            await self._alpaca(fact, text)
        else:
            await self._one(fact, self._key(fact, text))
        return self.source(fact)

    @staticmethod
    def _not_a_key(fact: ConnectFact) -> FinThesisError:
        return FinThesisError(
            f"That does not look like a {fact.name} key, so nothing was sent. Copy the key again."
        )

    def _key(self, fact: ConnectFact, text: str) -> str:
        """The key alone, or a line such as NAME=key."""
        found = re.fullmatch(rf"""(?:[A-Za-z_]+\s*=\s*)?["']?({fact.pattern})["']?""", text)
        if len(text) > _LONGEST or not found:
            raise self._not_a_key(fact)
        return found[1]

    async def _alpaca(self, fact: ConnectFact, text: str) -> None:
        if len(text) > _LONGEST:
            raise self._not_a_key(fact)
        found: dict[str, str] = {}
        others: list[str] = []
        for token in re.findall(r"[A-Za-z0-9/+]{16,}", text):
            if _ALPACA_ID.fullmatch(token):
                found["id"] = token
            elif re.fullmatch(fact.pattern, token):
                found["secret"] = token
            elif _PART.fullmatch(token):
                others.append(token)
        if found.get("id", "").startswith("AK"):
            raise FinThesisError(
                "That is a key of your live account. Choose the paper account and copy its key."
            )
        have = {**self._half, **found}
        # A part of another shape can only be the one still missing.
        if len(others) == 1 and len(have) == 1:
            have["secret" if "id" in have else "id"] = others[0]
        if not have or (not found and have == self._half):
            raise self._not_a_key(fact)
        if len(have) < 2:
            self._half = have
            return
        self._half = {}
        try:
            await self.brokerage.save(have["id"], have["secret"])
        except httpx.HTTPError:
            raise FinThesisError("No internet, or Alpaca could not be reached.") from None
        except FinThesisError as error:
            said = str(error)
            if "did not accept" in said:
                said += " If your account is new, confirm your email first."
            raise FinThesisError(said) from None

    async def _one(self, fact: ConnectFact, key: str) -> None:
        # Nothing is asked of a source with rules before they are accepted.
        if fact.id in SOURCES and (read := SOURCES[fact.id].INFO.rules):
            rules.require(self.downloads.context(source=fact.id), read)
        await keycheck.check(fact.id, fact.name, key, self.transport)
        if fact.openbb:
            openbb_keys.save(fact.openbb, key)
        else:
            self.downloads.keys.save(fact.id, key)

    def remove(self, id: str) -> ConnectSource:
        fact = self.fact(id)
        if fact.rules_only:
            raise HTTPException(404, "This source takes no key.")
        if fact.openbb:
            openbb_keys.remove(fact.openbb)
        elif fact.id == "alpaca":
            self._half = {}
            self.brokerage.remove()
        else:
            self.downloads.keys.remove(fact.id)
            if fact.id == "massive":
                self.downloads.stop_source(fact.id)
        return self.source(fact)


def router(connect: Connect) -> APIRouter:
    api = APIRouter(prefix="/connect")

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(409, str(error))

    @api.get("")
    def page() -> ConnectPage:
        return connect.page()

    @api.post("/{id}")
    async def paste(id: str, body: ConnectText) -> ConnectSource:
        try:
            return await connect.paste(id, body.text)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/{id}/remove")
    def remove(id: str) -> ConnectSource:
        try:
            return connect.remove(id)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    return api
