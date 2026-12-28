"""Get data for the sources with their own page. Every request to a source starts
with a button; opening a page reads only what is on this computer."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from forge.getdata import engine, more
from forge.getdata.jobs import GetJob, GetKind, GetPart, Queue
from forge.getdata.more import cryptohftdata, hyperliquid
from forge.getdata.more.base import SourceInfo, SourceMarket, SourcePlan, Web
from forge.getdata.targets import SourceTarget
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

_SHOWN = 30
_KEY = re.compile(r"[A-Za-z0-9._~+/=-]{8,512}")
_Part = Annotated[str, Query(pattern=r"^[a-z0-9_-]{0,40}$")]


class SourceState(BaseModel):
    info: SourceInfo
    connected: bool = False
    # False: the key is forgotten when Studio closes.
    kept: bool = True


class SourceMarkets(BaseModel):
    # None before the list was ever read.
    read: date | None = None
    total: int = 0
    found: list[SourceMarket] = Field(default_factory=list[SourceMarket])


class SourceList(BaseModel):
    venue: str = Field(default="", pattern=r"^[a-z0-9_]{0,40}$")
    data: str = Field(pattern=r"^[a-z0-9-]{1,40}$")


class SourceRequest(SourceList):
    symbols: list[str] = Field(min_length=1, max_length=20)
    first: date
    last: date
    refresh: bool = False
    # Where asking costs money: the name of a login and one clear yes.
    login: str = Field(default="", max_length=128)
    yes: bool = False


class SourceGet(SourceRequest):
    then: Literal["notebook", "download"] = "download"
    project: str | None = None
    editor: Literal["marimo", "jupyter"] = "marimo"


class SourceKey(BaseModel):
    # No limits here: a rejected value must never come back in an error.
    key: str


def _said(error: Exception) -> HTTPException:
    if isinstance(error, httpx.HTTPError):
        return HTTPException(409, f"The source could not be asked: {engine.why(error)}.")
    return HTTPException(409, str(error))


_ERRORS = (FinThesisError, OSError, httpx.HTTPError, ValueError)


def router(context: ApplicationContext, downloads: Queue) -> APIRouter:
    api = APIRouter(prefix="/more")

    def source(id: str) -> more.Source:
        if id not in more.SOURCES:
            raise HTTPException(404, "There is no such source.")
        return more.SOURCES[id]

    def listed(id: str, venue: str, data: str) -> Path:
        return (
            downloads.data_root / downloads.folder / ".lists" / f"{id}.{venue or '_'}.{data}.json"
        )

    def read(id: str, venue: str, data: str) -> tuple[date | None, list[SourceMarket]]:
        try:
            saved = json.loads(listed(id, venue, data).read_text())
            markets = [SourceMarket.model_validate(m) for m in saved["markets"]]
            return date.fromisoformat(saved["read"]), markets
        except (OSError, ValueError, KeyError, TypeError):
            return None, []

    def matching(id: str, venue: str, data: str, search: str) -> SourceMarkets:
        when, markets = read(id, venue, data)
        words = search.lower().split()
        found = [m for m in markets if all(w in f"{m.symbol} {m.label}".lower() for w in words)]
        # An exact symbol first, then the shortest, such as BTCUSDT before 1000BTC.
        first = search.strip().lower()
        found.sort(
            key=lambda m: (m.symbol.lower() != first, not m.symbol.lower().startswith(first))
        )
        return SourceMarkets(read=when, total=len(markets), found=found[:_SHOWN])

    def targets(id: str, body: SourceRequest) -> list[SourceTarget]:
        known = {m.symbol: m for m in read(id, body.venue, body.data)[1]}
        if missing := [s for s in body.symbols if s not in known]:
            raise FinThesisError(f"{missing[0]} is not in the source's list. Read the list again.")
        return [
            SourceTarget.model_validate(
                {
                    "source": id,
                    "venue": body.venue,
                    **known[symbol].model_dump(exclude={"label"}),
                }
            )
            for symbol in dict.fromkeys(body.symbols)
        ]

    @api.get("/{id}")
    def state(id: str) -> SourceState:
        info = source(id).INFO
        if not info.takes_key:
            return SourceState(info=info)
        return SourceState(
            info=info, connected=downloads.keys.get(id) is not None, kept=downloads.keys.kept(id)
        )

    @api.get("/{id}/markets")
    def markets(id: str, data: _Part, venue: _Part = "", search: str = "") -> SourceMarkets:
        source(id)
        return matching(id, venue, data, search[:60])

    @api.post("/{id}/markets")
    async def fetch(id: str, body: SourceList) -> SourceMarkets:
        try:
            found = await source(id).markets(downloads.context(source=id), body.venue, body.data)
            if not found:
                raise FinThesisError("The source sent an empty list.")
            path = listed(id, body.venue, body.data)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(
                    {
                        "read": datetime.now(UTC).date().isoformat(),
                        "markets": [m.model_dump() for m in found],
                    }
                )
            )
            temporary.replace(path)
        except _ERRORS as error:
            raise _said(error) from None
        return matching(id, body.venue, body.data, "")

    async def planned(id: str, body: SourceRequest) -> tuple[list[SourceTarget], SourcePlan]:
        if body.last < body.first:
            raise FinThesisError("The last day is before the first.")
        chosen = targets(id, body)
        ctx = downloads.context(source=id)
        ctx.refresh = body.refresh
        ctx.login = body.login
        return chosen, await source(id).plan(ctx, chosen, body.data, body.first, body.last)

    @api.get("/{id}/logins")
    async def logins(id: str) -> list[str]:
        if not source(id).INFO.takes_login:
            raise HTTPException(404, "This source takes no login.")
        try:
            return await hyperliquid.logins()
        except _ERRORS as error:
            raise _said(error) from None

    @api.post("/{id}/plan")
    async def plan(id: str, body: SourceRequest) -> SourcePlan:
        try:
            # Looking is charged too, so it needs its own yes.
            if source(id).INFO.cost and not (body.yes and body.login):
                raise FinThesisError("Say yes to the cost first, and choose a login.")
            return (await planned(id, body))[1]
        except _ERRORS as error:
            raise _said(error) from None

    @api.post("/{id}/queue")
    def get(id: str, body: SourceGet) -> GetJob:
        info = source(id).INFO
        try:
            if body.then == "notebook" and not body.project:
                raise FinThesisError("Choose a project for the notebook.")
            if body.last < body.first:
                raise FinThesisError("The last day is before the first.")
            if body.data not in {c.id for c in info.data}:
                raise FinThesisError("The source does not have this.")
            if info.cost and not (body.yes and body.login):
                raise FinThesisError("Say yes to the cost first, and choose a login.")
            kind: GetKind = body.data  # pyright: ignore[reportAssignmentType]
            job = GetJob(
                source=id,
                parts=[GetPart(target=t, kind=kind, data=kind) for t in targets(id, body)],
                first=body.first,
                last=body.last,
                refresh=body.refresh,
                confirmed=bool(info.cost),
                login=body.login,
                then=body.then,
                project=body.project,
                editor=body.editor,
            )
            return downloads.add(job)
        except _ERRORS as error:
            raise _said(error) from None

    @api.post("/cryptohftdata/key")
    async def save(body: SourceKey) -> SourceState:
        try:
            key = body.key.strip()
            if not _KEY.fullmatch(key):
                raise FinThesisError("That does not look like a key. Copy it again.")
            # Kept only once CryptoHFTData has accepted it.
            async with Web(downloads.context(source="cryptohftdata"), "CryptoHFTData", 1.0) as web:
                await cryptohftdata.token(web, key)
            downloads.keys.save("cryptohftdata", key)
        except _ERRORS as error:
            raise _said(error) from None
        return state("cryptohftdata")

    @api.post("/cryptohftdata/key/remove")
    def remove() -> SourceState:
        try:
            downloads.keys.remove("cryptohftdata")
        except _ERRORS as error:
            raise _said(error) from None
        return state("cryptohftdata")

    return api
