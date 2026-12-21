"""Registry-local catalogue readiness. Reading status never contacts providers."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from forge.historical.metadata.scope import EnrichmentScope
from forge.historical.metadata.service import enrich_registry
from forge.markets.capabilities import COLLECTION_VERSION, SCOPES, resolve_scopes
from forge.markets.models import Exchange, Market
from forge.markets.prerequisites import ensure_catalogue as ensure_catalogue
from forge.markets.progress import ProgressCallback
from forge.markets.ranking.workflow import reason
from forge.markets.service import collect
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_connection, pinned_registry, registry_id
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.paths import ProjectPaths

MAX_AGE = timedelta(days=1)


@dataclass(frozen=True)
class ScopeStatus:
    exchange: Exchange
    market: Market
    state: str
    completed_at: datetime | None
    collected: int
    error: str | None
    statistics_at: datetime | None
    statistics_state: str
    statistics_error: str | None


async def _status(
    c: AsyncConnection[TupleRow], requested: tuple[tuple[Exchange, Market], ...] = SCOPES
) -> tuple[ScopeStatus, ...]:
    # Only complete scope-wide certifications count. A newer failed refresh
    # should remain visible without discarding the previous successful timestamp.
    cursor = await c.execute(
        """
        WITH attempts AS (
            SELECT 'metadata' AS kind, id AS batch, status AS overall, source_outcomes
            FROM catalog_instrument_syncs
            WHERE scope_json->>'collection_version'=? AND scope_json->>'symbol' IS NULL
            UNION ALL
            SELECT 'statistics', id, status, source_outcomes
            FROM catalog_metric_refreshes
            WHERE scope_json->>'collection_version'=? AND scope_json->>'symbol' IS NULL
        ), scopes AS (
            SELECT kind,batch,j.value->>'exchange' venue,j.value->>'market' market,
                   j.value->>'status' state, j.value->>'collected' collected,
                   j.value->>'error' error,j.value->>'completed_at' finished,
                   overall IN ('complete','partial','cancelled') AND
                     j.value->>'status'='complete' certified
            FROM attempts, json_each(source_outcomes) j
            WHERE (j.value->>'exchange',j.value->>'market') IN (SELECT value->>0,value->>1 FROM json_each(?))
        ), recent AS (
            SELECT *,row_number() OVER (PARTITION BY kind,venue,market ORDER BY batch DESC) n,
                   max(batch) FILTER (WHERE certified) OVER (PARTITION BY kind,venue,market) last_ok
            FROM scopes
        )
        SELECT kind,venue,market,state,error,finished,collected,n,certified,
            CASE WHEN kind='metadata' AND certified THEN (
                SELECT count(*) FROM catalog_instrument_sync_members m
                JOIN catalog_instruments i ON i.id=m.instrument_id
                JOIN catalog_exchanges e ON e.id=i.exchange_id
                JOIN catalog_instrument_specs s ON s.instrument_id=i.id
                WHERE m.sync_id=batch AND e.code=venue AND i.market_category=market
            ) END
        FROM recent WHERE n=1 OR batch=last_ok
        """,
        (COLLECTION_VERSION, COLLECTION_VERSION, requested),
    )
    latest: dict[tuple[str, str, str], tuple[str, str | None]] = {}
    successful: dict[tuple[str, str, str], tuple[datetime, int]] = {}
    for (
        kind,
        exchange,
        market,
        state,
        error,
        finished,
        count,
        index,
        certified,
        stored,
    ) in await cursor.fetchall():
        key = (kind, exchange, market)
        if index == 1:
            latest[key] = ("running" if state == "complete" and not certified else state, error)
        if certified and finished and count is not None and (kind != "metadata" or count == stored):
            try:
                instant = datetime.fromisoformat(finished)
            except (TypeError, ValueError):
                continue
            if instant.tzinfo is not None:
                successful[key] = (instant, count)

    result: list[ScopeStatus] = []
    now = datetime.now(UTC)
    for exchange, market in requested:
        key = ("metadata", exchange, market)
        stats = ("statistics", exchange, market)
        state, error = latest.get(key, ("missing", None))
        observed, records = successful.get(key, (None, 0))
        if state == "complete":
            if observed is None:
                state = "missing"
            elif not timedelta() <= now - observed <= MAX_AGE:
                state = "stale"
        stats_state, stats_error = latest.get(stats, ("missing", None))
        stats_time = successful.get(stats, (None, 0))[0]
        if stats_state == "complete":
            if stats_time is None:
                stats_state = "missing"
            elif not timedelta() <= now - stats_time <= timedelta(hours=1):
                stats_state = "stale"
        result.append(
            ScopeStatus(
                exchange,
                market,
                state,
                observed,
                records,
                error,
                stats_time,
                stats_state,
                stats_error,
            )
        )
    return tuple(result)


async def scope_status(dsn: str) -> tuple[ScopeStatus, ...]:
    """Report each scope's last attempt and retained full-catalogue evidence."""
    async with database_connection(dsn) as c:
        return await _status(c)


async def ensure_metadata(
    dsn: str,
    settings: HttpSettings,
    *,
    exchanges: list[Exchange] | None = None,
    markets: list[Market] | None = None,
    paths: ProjectPaths | None = None,
    symbols: tuple[str, ...] = (),
    force: bool = False,
    stage: Callable[[str], None] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    progress: ProgressCallback | None = None,
) -> dict[str, object]:
    """Synchronize scopes under caller-owned access, optionally enriching historical evidence.

    Enrichment is local and independent of provider freshness. A cached scope can
    still have new raw archives or a previously interrupted enrichment.
    """
    requested = resolve_scopes(exchanges, markets)
    async with database_connection(dsn) as c:
        identity = await registry_id(c)
        statuses = () if force else await _status(c, requested)
    fresh: frozenset[tuple[Exchange, Market]] = frozenset(
        (s.exchange, s.market)
        for s in statuses
        if s.state == "complete" and (s.exchange, s.market) in requested
    )
    with pinned_registry(identity):
        result = await collect(
            dsn,
            settings,
            metadata=True,
            exchanges=exchanges,
            markets=markets,
            transport=transport,
            progress=progress,
            skip_scopes=fresh,
        )
        if paths is not None and result.get("status") != "cancelled":
            if stage:
                stage("Historical metadata")
            try:
                enrichment = await enrich_registry(
                    dsn, paths, scope=EnrichmentScope(markets=requested, symbols=symbols)
                )
            except Exception as error:
                enrichment = {"status": "failed", "error": reason(error)}
            result["historical_metadata"] = enrichment
            if enrichment.get("status") != "complete":
                result["status"] = "partial"
    return {**result, "cached": [f"{e}.{m}" for e, m in requested if (e, m) in fresh]}
