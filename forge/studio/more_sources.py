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

from forge.getdata import engine, more, use
from forge.getdata.jobs import GetJob, GetKind, GetPart, Queue
from forge.getdata.more import cryptohftdata, delete, hyperliquid, kalshi, massive, rules
from forge.getdata.more.base import Rules, SourceInfo, SourceMarket, SourcePlan, Web
from forge.getdata.targets import SourceTarget
from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

_SHOWN = 30
# A search can find several questions, each with several markets.
_FOUND = 100
_SEARCHES = {"massive": massive.search, "kalshi": kalshi.search}
_KEY = re.compile(r"[A-Za-z0-9._~+/=-]{8,512}")
_Part = Annotated[str, Query(pattern=r"^[a-z0-9_-]{0,40}$")]


class SourceState(BaseModel):
    info: SourceInfo
    # When the rules as they read now were accepted.
    accepted: date | None = None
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


class SourceFind(SourceList):
    search: str = Field(default="", max_length=60)


class RulesYes(BaseModel):
    version: str = Field(max_length=40)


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
                    **known[symbol].model_dump(exclude={"label", "group", "note"}),
                }
            )
            for symbol in dict.fromkeys(body.symbols)
        ]

    @api.get("/project/{project_id}/rules")
    def project_rules(project_id: str) -> list[Rules]:
        """The rules of the sources whose data this project uses."""
        try:
            project = projects.resolve(context.paths, project_id)
            text = "\n".join(use.listed(project))
            for name in editors.notebooks(project):
                path = project.directory / "notebooks" / name
                if path.is_file() and not path.is_symlink():
                    text += "\n" + path.read_bytes()[: 4 * 1024**2].decode("utf-8", "replace")
        except _ERRORS as error:
            raise _said(error) from None
        return [
            info.rules
            for info in (found.INFO for found in more.SOURCES.values())
            if info.rules and re.search(rf"downloads(-testing)?/{info.id}/|(^|\n){info.id}/", text)
        ]

    @api.get("/{id}")
    def state(id: str) -> SourceState:
        info = source(id).INFO
        found = SourceState(info=info)
        if info.rules:
            said = rules.accepted(downloads.data_root / downloads.folder, info.rules)
            found.accepted = date.fromisoformat(said.date) if said else None
        if info.takes_key:
            found.connected = downloads.keys.get(id) is not None
            found.kept = downloads.keys.kept(id)
        return found

    def ruled(id: str) -> Rules:
        found = source(id).INFO.rules
        if not found:
            raise HTTPException(404, "This source has no rules to accept.")
        return found

    @api.post("/{id}/rules")
    def accept(id: str, body: RulesYes) -> SourceState:
        try:
            rules.accept(downloads.data_root / downloads.folder, ruled(id), body.version)
        except _ERRORS as error:
            raise _said(error) from None
        return state(id)

    @api.post("/{id}/rules/withdraw")
    def withdraw(id: str) -> SourceState:
        try:
            rules.withdraw(downloads.data_root / downloads.folder, ruled(id))
            downloads.stop_source(id)
        except _ERRORS as error:
            raise _said(error) from None
        return state(id)

    @api.get("/{id}/markets")
    def markets(id: str, data: _Part, venue: _Part = "", search: str = "") -> SourceMarkets:
        source(id)
        return matching(id, venue, data, search[:60])

    @api.post("/{id}/markets")
    async def fetch(id: str, body: SourceFind) -> SourceMarkets:
        try:
            chosen = source(id)
            ctx = downloads.context(source=id)
            matches: list[SourceMarket] = []
            if chosen.INFO.searches:
                found = matches = await _SEARCHES[id](ctx, body.data, body.search)
                # What was found before stays, so that chosen symbols are still known.
                known = {m.symbol: m for m in read(id, body.venue, body.data)[1]}
                found = list((known | {m.symbol: m for m in found}).values())
            else:
                found = await chosen.markets(ctx, body.venue, body.data)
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
        if not matches:
            return matching(id, body.venue, body.data, body.search)
        # The source matched these itself; an exact symbol goes first.
        matches.sort(key=lambda m: m.symbol.lower() != body.search.strip().lower())
        return SourceMarkets(
            read=datetime.now(UTC).date(), total=len(matches), found=matches[:_FOUND]
        )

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
            if info.rules:
                rules.require(downloads.context(source=id), info.rules)
            if info.key_required and downloads.keys.get(id) is None:
                raise FinThesisError(f"Save your {info.name} key first.")
            choice = next(c for c in info.data if c.id == body.data)
            kind: GetKind = choice.kind or body.data  # pyright: ignore[reportAssignmentType]
            job = GetJob(
                source=id,
                parts=[GetPart(target=t, kind=kind, data=body.data) for t in targets(id, body)],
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

    @api.post("/{id}/key")
    async def save(id: str, body: SourceKey) -> SourceState:
        info = source(id).INFO
        if not info.takes_key:
            raise HTTPException(404, "This source takes no key.")
        try:
            key = body.key.strip()
            if not _KEY.fullmatch(key):
                raise FinThesisError("That does not look like a key. Copy it again.")
            # Kept only once the source has accepted it.
            ctx = downloads.context(source=id)
            if id == "massive":
                await massive.check_key(ctx, key)
            else:
                async with Web(ctx, info.name, 1.0) as web:
                    await cryptohftdata.token(web, key)
            downloads.keys.save(id, key)
        except _ERRORS as error:
            raise _said(error) from None
        return state(id)

    @api.post("/{id}/key/remove")
    def remove(id: str) -> SourceState:
        if not source(id).INFO.takes_key:
            raise HTTPException(404, "This source takes no key.")
        try:
            downloads.keys.remove(id)
            if source(id).INFO.key_required:
                downloads.stop_source(id)
        except _ERRORS as error:
            raise _said(error) from None
        return state(id)

    @api.get("/{id}/everything")
    def everything(id: str) -> delete.Everything:
        ruled(id)
        try:
            return delete.everything(downloads.store(), downloads.data_root, downloads.folder, id)
        except _ERRORS as error:
            raise _said(error) from None

    @api.post("/{id}/everything/delete")
    def delete_everything(id: str) -> delete.Everything:
        ruled(id)
        try:
            # Nothing may start while it goes.
            with downloads.idle(id):
                return delete.delete(downloads.store(), downloads.data_root, downloads.folder, id)
        except _ERRORS as error:
            raise _said(error) from None

    return api
