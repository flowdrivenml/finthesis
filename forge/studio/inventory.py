"""Recorded market facts, catalogue evidence and explicitly reviewed local or provider writes."""

import json
import tomllib
from dataclasses import asdict
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.application.actions import BY_KEY, Values
from forge.application.controller import Controller
from forge.application.services import ranks
from forge.catalog import models, service
from forge.historical.archives.storage.files import disk
from forge.markets import repository
from forge.markets.capabilities import SCOPES, resolve_scopes
from forge.markets.models import Exchange, Market, MarketDataError, array, obj
from forge.markets.progress import CollectionProgress
from forge.markets.ranking import service as ranking
from forge.markets.ranking.coordination import ranking_lock
from forge.markets.ranking.deletion import delete_snapshots
from forge.markets.readiness import scope_status
from forge.shared.database.connection import (
    database_connection,
    database_dsn,
    pinned_registry,
    selected_registry_id,
)
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.redaction import redact_fields
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import market_policies as policies
from forge.studio.market_policies import DeleteRequest, PolicyDraft, PublishRequest

type Entity = Literal["exchange", "instrument", "specs"]
type Contract = Literal["spot", "perpetual", "future"]
type Offset = Annotated[int, Query(ge=0, le=10000000)]
type Search = Annotated[str, Query(max_length=128)]
LIMIT = 25


class InventoryPage(BaseModel):
    rows: list[dict[str, str]]
    more: bool


class MarketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["sync", "refresh", "ensure"]
    exchange: Exchange | Annotated[list[Exchange], Field(min_length=1, max_length=5)]
    market: Market | Annotated[list[Market], Field(min_length=1, max_length=3)]
    instrument: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$")

    def selection(self) -> tuple[list[Exchange], list[Market]]:
        if self.instrument and self.action == "ensure":
            raise HTTPException(422, "Cached collection is available for whole markets only.")
        exchanges: list[Exchange] = (
            [self.exchange] if isinstance(self.exchange, str) else self.exchange
        )
        markets: list[Market] = [self.market] if isinstance(self.market, str) else self.market
        return exchanges, markets


class Initialization(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    action: Literal["init"]


class CatalogueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    entity: Entity
    declaration: str = Field(min_length=1, max_length=32768)


type InventoryRequest = (
    MarketRequest | CatalogueRequest | Initialization | PolicyDraft | PublishRequest | DeleteRequest
)


class InventoryReview(BaseModel):
    token: str
    registry: str
    effect: str
    detail: dict[str, str]
    snapshots: dict[str, str] = Field(default_factory=dict[str, str])


class InventoryConfirmation(BaseModel):
    token: str = Field(pattern="^[0-9a-f]{32}$")


def facts(row: dict[str, object]) -> dict[str, str]:
    def display(value: object) -> str:
        if isinstance(value, dict | list):
            rendered = json.dumps(value, default=str, ensure_ascii=False)
        else:
            rendered = str(value)
        return safe_text(
            rendered if len(rendered) <= 8192 else rendered[:8192] + "…", multiline=True
        )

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
    pending: dict[str, tuple[float, InventoryReview, InventoryRequest]] = {}

    @api.get("/status")
    async def status() -> dict[str, object]:
        operation = owner.current
        active = bool(
            owner.active()
            and operation
            and (operation.title == "init" or operation.title.startswith("markets "))
        )
        progress = operation.snapshot() if active and operation else None
        return {
            "scopes": [
                {
                    **asdict(s),
                    "error": safe_text(s.error)[:512] if s.error else None,
                    "statistics_error": safe_text(s.statistics_error)[:512]
                    if s.statistics_error
                    else None,
                }
                for s in await scope_status(dsn)
            ],
            "active": active,
            "stage": progress
            if isinstance(progress, str)
            else operation.title
            if active and operation
            else None,
            "progress": asdict(progress) if isinstance(progress, CollectionProgress) else None,
        }

    @api.get("/markets")
    async def markets(
        search: Search = "",
        offset: Offset = 0,
        sort: Literal[
            "identity", "turnover", "observed", "measured", "symbol", "exchange", "fetched"
        ] = "identity",
        order: Literal["asc", "desc"] | None = None,
        base_asset: Search = "",
        quote_asset: Search = "",
        settlement_asset: Search = "",
        match: Search = "",
        symbol: Search = "",
        status: Search = "",
        instrument_type: Contract | None = None,
        availability: Literal["available", "missing"] | None = None,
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
                    order=order,
                    base_asset=base_asset or None,
                    quote_asset=quote_asset or None,
                    match=match or None,
                    symbol=symbol or None,
                    status=status or None,
                    settlement_asset=settlement_asset or None,
                    instrument_type=instrument_type,
                    availability=availability,
                )
            )

    @api.get("/catalogue")
    async def catalogue(
        entity: Literal["exchange", "instrument"],
        search: Search = "",
        offset: Offset = 0,
        exchange: Search = "",
        instrument: Search = "",
        market_category: Search = "",
        instrument_type: Search = "",
        status: Search = "",
        base_asset: Search = "",
        quote_asset: Search = "",
        settlement_asset: Search = "",
        sort: Search = "",
        order: Literal["asc", "desc"] | None = None,
    ) -> InventoryPage:
        async with database_connection(dsn) as c:
            result = await service.browse(
                c,
                entity,
                None,
                limit=LIMIT + 1,
                offset=offset,
                search=search,
                filters={
                    k: v
                    for k, v in {
                        "exchange": exchange,
                        "instrument": instrument,
                        "market_category": market_category,
                        "instrument_type": instrument_type,
                        "status": status,
                        "base_asset": base_asset,
                        "quote_asset": quote_asset,
                        "settlement_asset": settlement_asset,
                    }.items()
                    if v
                },
                sort=sort or None,
                order=order,
            )
            return page(result[entity + "s"])

    @api.post("/catalogue/validate")
    async def validate_declaration(request: CatalogueRequest) -> dict[str, str]:
        return facts(declaration(request).model_dump())

    @api.get("/evidence")
    async def evidence(
        search: Search = "",
        offset: Offset = 0,
        current: bool = False,
        sort: Literal["identity", "id", "observed", "kind"] = "identity",
        order: Literal["asc", "desc"] | None = None,
    ) -> InventoryPage:
        async with database_connection(dsn) as c:
            result = await service.browse(
                c,
                "specs",
                None,
                limit=LIMIT + 1,
                offset=offset,
                search=search,
                sort=sort,
                order=order,
            )
            return page(result["current_specifications" if current else "specifications"])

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
        search: Search = "",
        offset: Offset = 0,
        snapshot: UUID | None = None,
        sort: Search = "",
        order: Literal["asc", "desc"] | None = None,
        currency: Search = "",
        universe: Literal["partial", "complete"] | None = None,
        instrument_type: Contract | None = None,
        base_asset: Search = "",
        quote_asset: Search = "",
        excluded: bool = True,
        conversion: Search = "",
    ) -> InventoryPage:
        async with database_connection(dsn) as c, ranking_lock(c, shared=True):
            if snapshot is None:
                return page(
                    await ranking.list_snapshots(
                        c,
                        limit=LIMIT + 1,
                        offset=offset,
                        search=search,
                        currency=currency or None,
                        universe=universe,
                        sort=sort or None,
                        order=order,
                    )
                )
            details = await ranking.show(
                c,
                snapshot,
                match=search or None,
                sort=sort or None,
                order=order,
                instrument_type=instrument_type,
                base_asset=base_asset or None,
                quote_asset=quote_asset or None,
            )
            entries = [obj(item) for item in array(details["entries"])]
            if not excluded:
                entries = [e for e in entries if e.get("position") is not None]
            if conversion:
                entries = [
                    e
                    for e in entries
                    if conversion in {str(e["position"]), e["instrument_reference"]}
                ]
            return page(entries[offset : offset + LIMIT + 1])

    @api.get("/snapshot")
    async def history(snapshot: UUID) -> dict[str, str]:
        async with database_connection(dsn) as c, ranking_lock(c, shared=True):
            return facts(await ranking.snapshot_header(c, snapshot))

    @api.get("/policies")
    async def library() -> dict[str, object]:
        return await disk(policies.library, context.paths)

    @api.get("/policy")
    async def read_policy(name: policies.Name) -> dict[str, str]:
        source = await disk(policies.load, context.paths, name)
        return facts(policies.validate(source.submitted.decode()))

    @api.get("/policy/source")
    async def source(name: policies.Name) -> dict[str, str]:
        policy = await disk(policies.load, context.paths, name)
        return {"text": policy.submitted.decode(), "version": policy.digest}

    @api.post("/policy/validate")
    async def validate(request: PolicyDraft) -> dict[str, str]:
        return facts(policies.validate(request.text))

    async def inspect(request: InventoryRequest, token: str) -> InventoryReview:
        registry = await selected_registry_id(root)
        snapshots: dict[str, str] = {}
        if isinstance(request, MarketRequest):
            effect = {
                "sync": "Request and store market metadata",
                "refresh": "Request and store current observations",
                "ensure": "Synchronize missing, failed and stale scopes and enrich local historical metadata",
            }[request.action]
            try:
                scopes = resolve_scopes(*request.selection())
            except MarketDataError as error:
                raise HTTPException(422, str(error)) from error
            detail = facts(request.model_dump(exclude_none=True))
            if isinstance(request.exchange, list) or isinstance(request.market, list):
                detail["supported scopes"] = ", ".join(f"{e}.{m}" for e, m in scopes)
            if request.action == "ensure":
                detail["cached"] = (
                    ", ".join(
                        f"{s.exchange}.{s.market}"
                        for s in await scope_status(dsn)
                        if s.state == "complete" and (s.exchange, s.market) in scopes
                    )
                    or "None"
                )
        elif isinstance(request, Initialization):
            effect = "Initialize every market, enrich historical metadata and publish both rankings"
            detail = {
                "provider requests": ", ".join(f"{e}.{m}" for e, m in SCOPES),
                "rankings": "turnover, volume",
            }
        elif isinstance(request, PolicyDraft):
            effect = "Replace reviewed policy" if request.version else "Create a ranking policy"
            detail = facts(await disk(policies.inspect, context.paths, request))
        elif isinstance(request, PublishRequest):
            effect = (
                "Publish from stored observations"
                if request.action == "build"
                else "Request observations from every market and publish rankings"
            )
            detail = await disk(policies.publications, context.paths, request)
        elif isinstance(request, DeleteRequest):
            if bool(request.selector) == request.all_snapshots:
                raise HTTPException(422, "Select a policy, snapshot ID or all snapshots.")
            async with database_connection(dsn) as c:
                result = await delete_snapshots(
                    c, context.paths, request.selector, all_snapshots=request.all_snapshots
                )
            for item in array(result.pop("snapshots")):
                row = obj(item)
                snapshots[str(row["id"])] = str(row["result"])
            effect = "Delete eligible ranking snapshots and their evidence permanently"
            detail = facts(result)
        else:
            model = declaration(request)
            async with database_connection(dsn) as c:
                result = await service.preview_add(c, model)
            effect = str(result.get("operation", "Register specification evidence"))
            detail = facts({**model.model_dump(), **result})
        return InventoryReview(
            token=token, registry=registry, effect=effect, detail=detail, snapshots=snapshots
        )

    @api.post("/review")
    async def review(request: InventoryRequest) -> InventoryReview:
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
        if isinstance(request, (PolicyDraft, CatalogueRequest)):
            with WorkspaceOwnership(context.paths), pinned_registry(plan.registry):
                if isinstance(request, PolicyDraft):
                    await disk(policies.save, context.paths, request)
                    return {"policy": request.name, "status": "saved"}
                async with database_connection(dsn) as c:
                    return facts(await service.add(c, declaration(request)))
        owner.registry_identity = plan.registry
        if isinstance(request, MarketRequest):
            exchanges, markets = request.selection()
            owner.launch(
                BY_KEY["markets " + request.action],
                {
                    "exchanges": ",".join(exchanges),
                    "markets": ",".join(markets),
                    "instrument": request.instrument or "",
                },
            )
        elif isinstance(request, Initialization):
            owner.launch(BY_KEY["init"], {})
        elif isinstance(request, DeleteRequest):
            if "eligible" not in plan.snapshots.values():
                raise HTTPException(409, "No eligible ranking snapshots.")
            values: Values = {"reference": request.selector or "", "all": request.all_snapshots}
            expected = frozenset(plan.snapshots)
            eligible = frozenset(
                key for key, state in plan.snapshots.items() if state == "eligible"
            )
            owner.launch(
                BY_KEY["markets rank delete"],
                values,
                apply=lambda: ranks(
                    "delete", values, context, lambda _: None, reviewed=(expected, eligible)
                ),
            )
        else:
            values = {"reference": request.name or ""}

            async def publish() -> object:
                if await disk(policies.publications, context.paths, request) != plan.detail:
                    raise HTTPException(409, "The reviewed policy changed.")

                def progress(value: object) -> None:
                    if owner.current:
                        owner.current.progress = value

                return await ranks(request.action, values, context, progress)

            owner.launch(BY_KEY["markets rank " + request.action], values, apply=publish)
        assert owner.current
        return {"operation": owner.current.id}

    return api
