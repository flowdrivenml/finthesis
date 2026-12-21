"""Recorded market facts, catalogue evidence and explicitly reviewed local or provider writes."""

import json
import tomllib
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.application.actions import BY_KEY
from forge.application.controller import Controller
from forge.catalog import models, service
from forge.historical.archives.storage.files import disk
from forge.markets import repository
from forge.markets.models import Exchange, Market, array, obj
from forge.markets.ranking import policy
from forge.markets.ranking import service as ranking
from forge.markets.ranking.coordination import ranking_lock
from forge.shared.database.connection import database_connection, database_dsn, selected_registry_id
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.redaction import redact_fields
from forge.startup.context import ApplicationContext

type Entity = Literal["exchange", "instrument", "specs"]
type Policy = Literal["turnover", "volume"]
type Offset = Annotated[int, Query(ge=0, le=10000000)]
type Search = Annotated[str, Query(max_length=128)]
LIMIT = 25


class InventoryPage(BaseModel):
    rows: list[dict[str, str]]
    more: bool


class MarketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["sync", "refresh"]
    exchange: Exchange
    market: Market


class CatalogueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    entity: Entity
    declaration: str = Field(min_length=1, max_length=32768)


class InventoryReview(BaseModel):
    token: str
    registry: str
    effect: str
    detail: dict[str, str]


class InventoryConfirmation(BaseModel):
    token: str = Field(pattern="^[0-9a-f]{32}$")


def facts(row: dict[str, object]) -> dict[str, str]:
    def display(value: object) -> str:
        if isinstance(value, dict | list):
            rendered = json.dumps(value, default=str, ensure_ascii=False)
        else:
            rendered = str(value)
        return rendered if len(rendered) <= 2048 else rendered[:2048] + "…"

    return {k: display(v) for k, v in obj(redact_fields(row)).items() if v is not None}


def page(rows: list[dict[str, object]]) -> InventoryPage:
    return InventoryPage(rows=[facts(r) for r in rows[:LIMIT]], more=len(rows) > LIMIT)


def declaration(
    request: CatalogueRequest,
) -> models.Exchange | models.Instrument | models.Specification:
    try:
        return models.MODELS[request.entity].model_validate(tomllib.loads(request.declaration))
    except (ValidationError, tomllib.TOMLDecodeError) as exc:
        raise HTTPException(422, "Check the declaration fields, units and TOML syntax.") from exc


def router(context: ApplicationContext, owner: Controller) -> APIRouter:
    api = APIRouter(prefix="/inventory")
    root = context.paths.root
    dsn = database_dsn(root, testing=context.testing)
    pending: dict[str, tuple[float, InventoryReview, MarketRequest | CatalogueRequest]] = {}

    @api.get("/markets")
    async def markets(
        search: Search = "",
        offset: Offset = 0,
        sort: Literal["identity", "turnover", "observed"] = "identity",
        exchange: Search = "",
        market: Market | None = None,
    ) -> InventoryPage:
        async with database_connection(dsn) as c:
            return page(
                await repository.browse(
                    c,
                    search=search or None,
                    offset=offset,
                    limit=LIMIT + 1,
                    sort=sort,
                    exchange=exchange or None,
                    market=market,
                    symbol=None,
                )
            )

    @api.get("/catalogue")
    async def catalogue(
        entity: Literal["exchange", "instrument"], search: Search = "", offset: Offset = 0
    ) -> InventoryPage:
        async with database_connection(dsn) as c:
            result = await service.browse(
                c, entity, None, limit=LIMIT + 1, offset=offset, search=search
            )
            return page(result[entity + "s"])

    @api.get("/specifications")
    async def specifications(
        identity: Annotated[str, Query(max_length=320)], offset: Offset = 0
    ) -> InventoryPage:
        async with database_connection(dsn) as c:
            result = await service.browse(c, "specs", identity)
            records: list[dict[str, object]] = []
            if result["current"]:
                records.append({"basis": "Current specification", **result["current"]})
            for entry in result["evidence"]:
                definition = obj(entry["definition"])
                records.append(
                    {
                        "basis": entry["evidence_kind"],
                        "valid_from": definition.get("valid_from"),
                        "valid_to": definition.get("valid_to"),
                        **entry,
                    }
                )
            return page(records[offset : offset + LIMIT + 1])

    @api.get("/rankings")
    async def rankings(
        search: Search = "", offset: Offset = 0, snapshot: UUID | None = None
    ) -> InventoryPage:
        async with database_connection(dsn) as c, ranking_lock(c, shared=True):
            if snapshot is None:
                return page(
                    await ranking.list_snapshots(c, limit=LIMIT + 1, offset=offset, search=search)
                )
            details = await ranking.show(c, snapshot, match=search or None)
            return page(
                [obj(item) for item in array(details["entries"])[offset : offset + LIMIT + 1]]
            )

    @api.get("/policy")
    async def read_policy(name: Policy) -> dict[str, str]:
        path = context.paths.config_dir / "markets/rankings" / (name + ".toml")
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
            raise HTTPException(409, "The selected local policy is missing or unavailable.")
        return facts(policy.policy_document(await disk(policy.load_policy, path)))

    async def inspect(request: MarketRequest | CatalogueRequest, token: str) -> InventoryReview:
        registry = await selected_registry_id(root)
        if isinstance(request, MarketRequest):
            effect = (
                "Request and store market metadata"
                if request.action == "sync"
                else "Request and store current observations"
            )
            detail = facts(request.model_dump())
        else:
            model = declaration(request)
            async with database_connection(dsn) as c:
                result = await service.preview_add(c, model)
            effect = str(result.get("operation", "Register specification evidence"))
            detail = facts({**model.model_dump(), **result})
        return InventoryReview(token=token, registry=registry, effect=effect, detail=detail)

    @api.post("/review")
    async def review(request: MarketRequest | CatalogueRequest) -> InventoryReview:
        plan = await inspect(request, uuid4().hex)
        if len(pending) >= 32:
            pending.pop(next(iter(pending)))
        pending[plan.token] = (monotonic() + 300, plan, request)
        return plan

    @api.post("/confirm")
    async def confirm(body: InventoryConfirmation) -> dict[str, str]:
        item = pending.pop(body.token, None)
        if not item or monotonic() > item[0]:
            raise HTTPException(409, "The review expired. Check the selection again.")
        _, plan, request = item
        if await inspect(request, body.token) != plan or owner.active():
            raise HTTPException(409, "Workspace busy or evidence changed. Review again.")
        if isinstance(request, MarketRequest):
            owner.registry_identity = plan.registry
            owner.launch(
                BY_KEY["markets " + request.action],
                {"exchanges": request.exchange, "markets": request.market},
            )
            assert owner.current
            return {"operation": owner.current.id}
        with WorkspaceOwnership(context.paths):
            async with database_connection(dsn) as c:
                return facts(await service.add(c, declaration(request)))

    return api
