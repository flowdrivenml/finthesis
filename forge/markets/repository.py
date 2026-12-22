"""Short catalogue transactions and append-only metric provenance."""

import json
import sqlite3
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from forge.markets.filters import symbol_pattern
from forge.markets.models import Exchange, Instrument, Market, MarketDataError, Observation
from forge.markets.sorting import MARKETS
from forge.shared.database.sqlite import (
    AsyncConnection,
    TupleRow,
    class_row,
    dict_row,
    json_text,
    parameters,
)


def json_value(value: object) -> str:
    return json_text(json.loads(json.dumps(value, default=str)))


def _execute(c: sqlite3.Connection, query: str, values: TupleRow) -> sqlite3.Cursor:
    return c.execute(query, parameters(values))


async def save_instruments(
    c: AsyncConnection[TupleRow], items: list[Instrument], fetched: datetime, *, sync_id: int
) -> None:
    """Commit a validated chunk in one worker turn, never across an HTTP await."""

    def insert() -> None:
        for item in items:
            _instrument(c.raw, item, fetched, sync_id)

    async with c.transaction():
        await c.run(insert)


async def save_instrument(
    c: AsyncConnection[TupleRow],
    instrument: Instrument,
    fetched: datetime,
    *,
    sync_id: int | None = None,
) -> int:
    async with c.transaction():
        return await c.run(_instrument, c.raw, instrument, fetched, sync_id)


def _instrument(
    c: sqlite3.Connection, i: Instrument, fetched: datetime, sync_id: int | None
) -> int:
    cur = _execute(
        c,
        """INSERT INTO catalog_instruments AS existing
        (exchange_id,symbol,instrument_type,market_category,base_asset,quote_asset,settlement_asset,status,updated_at,launch_time_ns,expiry_ns)
        SELECT id,?,?,?,?,?,?,?,?,?,? FROM catalog_exchanges WHERE code=?
        ON CONFLICT(exchange_id,instrument_type,market_category,symbol) DO UPDATE SET
          base_asset=EXCLUDED.base_asset,quote_asset=EXCLUDED.quote_asset,settlement_asset=EXCLUDED.settlement_asset,
          status=EXCLUDED.status,updated_at=EXCLUDED.updated_at,launch_time_ns=COALESCE(EXCLUDED.launch_time_ns,existing.launch_time_ns),expiry_ns=CASE WHEN EXCLUDED.instrument_type='future' THEN COALESCE(EXCLUDED.expiry_ns,existing.expiry_ns) ELSE NULL END
        WHERE existing.updated_at<=EXCLUDED.updated_at RETURNING id""",
        (
            i.symbol,
            i.instrument_type,
            i.market,
            i.base,
            i.quote,
            i.settlement,
            i.source_status or ("active" if i.active else "inactive"),
            fetched,
            i.launch_time_ns,
            i.expiry_ns,
            i.exchange,
        ),
    )
    row = cur.fetchone()
    if row is None:
        cur = _execute(
            c,
            """SELECT i.id FROM catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id
            WHERE e.code=? AND i.symbol=? AND i.market_category=? AND i.instrument_type=?""",
            (i.exchange, i.symbol, i.market, i.instrument_type),
        )
        row = cur.fetchone()
    if row is None:
        raise MarketDataError("Exchange is not registered.")
    instrument_id: int = row[0]
    _execute(
        c,
        """INSERT INTO catalog_instrument_specs AS old
        (instrument_id,quantity_type,contract_value,contract_value_asset,tick_size,qty_step,fetched_at,min_qty,max_qty,min_notional)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(instrument_id) DO UPDATE SET
        quantity_type=EXCLUDED.quantity_type,contract_value=EXCLUDED.contract_value,contract_value_asset=EXCLUDED.contract_value_asset,
        tick_size=EXCLUDED.tick_size,qty_step=EXCLUDED.qty_step,min_qty=EXCLUDED.min_qty,max_qty=EXCLUDED.max_qty,min_notional=EXCLUDED.min_notional,fetched_at=EXCLUDED.fetched_at WHERE old.fetched_at<=EXCLUDED.fetched_at""",
        (
            instrument_id,
            i.quantity_type,
            i.contract_value,
            i.contract_unit,
            i.tick_size,
            i.qty_step,
            fetched,
            i.min_qty,
            i.max_qty,
            i.min_notional,
        ),
    )
    _execute(
        c,
        "INSERT INTO catalog_instrument_api_raw(instrument_id,fetched_at,raw_json) VALUES(?,?,?)",
        (instrument_id, fetched, json_value(i.raw)),
    )
    if sync_id is not None:
        _execute(
            c,
            "INSERT INTO catalog_instrument_sync_members(sync_id,instrument_id) VALUES(?,?) ON CONFLICT DO NOTHING",
            (sync_id, instrument_id),
        )
    return instrument_id


@dataclass(frozen=True)
class StoredInstrument:
    id: int
    exchange: Exchange
    market: Market
    symbol: str
    base: str
    quote: str
    settlement: str | None
    quantity_type: str
    contract_value: Decimal | None
    contract_unit: str | None
    tick_size: Decimal | None
    qty_step: Decimal | None
    status: str | None
    instrument_type: str = "perpetual"
    qualified_reference: bool = False
    launch_time_ns: int | None = None
    expiry_ns: int | None = None
    min_qty: Decimal | None = None
    max_qty: Decimal | None = None
    min_notional: Decimal | None = None
    raw: dict[str, object] = field(default_factory=dict[str, object])

    @property
    def reference(self) -> str:
        kind = f"{self.instrument_type}." if self.qualified_reference else ""
        return f"{self.exchange}.{self.market}.{kind}{self.symbol}"

    def model(self) -> Instrument:
        return Instrument.model_validate(
            {
                **{k: v for k, v in self.__dict__.items() if k not in {"id", "status"}},
                "source_status": self.status,
                "active": self.status
                in {"active", "TRADING", "Trading", "live", "tradable", "online"},
            }
        )


async def instruments(
    c: AsyncConnection[TupleRow],
    exchange: str | None = None,
    market: str | None = None,
    *,
    limit: int = 10000,
    symbol: str | None = None,
    after_id: int = 0,
    sync_id: int | None = None,
    exchanges: list[str] | None = None,
    markets: list[str] | None = None,
    references: list[str] | None = None,
    active_only: bool = False,
) -> list[StoredInstrument]:
    if not 1 <= limit <= 10000:
        raise MarketDataError("Instrument limit must be 1..10000.")
    async with c.cursor(row_factory=class_row(StoredInstrument)) as cur:
        await cur.execute(
            """SELECT i.id,e.code AS exchange,i.market_category AS market,i.symbol,i.base_asset AS base,i.quote_asset AS quote,
            i.settlement_asset AS settlement,s.quantity_type,s.contract_value,s.contract_value_asset AS contract_unit,s.tick_size,s.qty_step,i.status,i.instrument_type,i.launch_time_ns,i.expiry_ns,s.min_qty,s.max_qty,s.min_notional,
            COALESCE(metadata.raw_json,'{}') AS "raw [JSON_TEXT]",
            EXISTS(SELECT 1 FROM catalog_instruments other WHERE other.exchange_id=i.exchange_id AND other.market_category=i.market_category AND other.symbol=i.symbol AND other.id<>i.id) AS qualified_reference
            FROM catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id JOIN catalog_instrument_specs s ON s.instrument_id=i.id
            LEFT JOIN catalog_instrument_api_raw metadata ON metadata.id=(SELECT id FROM catalog_instrument_api_raw
                WHERE instrument_id=i.id AND e.code='bitget' ORDER BY fetched_at DESC,id DESC LIMIT 1)
            WHERE (? IS NULL OR e.code=?) AND (? IS NULL OR i.market_category=?)
              AND (? IS NULL OR i.symbol=?) AND i.instrument_type IN ('spot','perpetual','future')
              AND i.id>? AND (? IS NULL OR e.code IN (SELECT value FROM json_each(?))) AND (? IS NULL OR i.market_category IN (SELECT value FROM json_each(?)))
              AND (? IS NULL OR e.code||'.'||i.market_category||'.'||i.symbol IN (SELECT value FROM json_each(?)) OR e.code||'.'||i.market_category||'.'||i.instrument_type||'.'||i.symbol IN (SELECT value FROM json_each(?)))
              AND (NOT ? OR (i.status IN ('active','TRADING','Trading','live','tradable','online') AND (i.expiry_ns IS NULL OR i.expiry_ns>unixepoch()*1000000000)))
              AND (? IS NULL OR EXISTS(SELECT 1 FROM catalog_instrument_sync_members member WHERE member.instrument_id=i.id AND member.sync_id=?))
            ORDER BY i.id LIMIT ?""",
            (
                exchange,
                exchange,
                market,
                market,
                symbol,
                symbol,
                after_id,
                exchanges,
                exchanges,
                markets,
                markets,
                references,
                references,
                references,
                active_only,
                sync_id,
                sync_id,
                limit,
            ),
        )
        result = list(await cur.fetchall())
        if references and any(
            i.qualified_reference and f"{i.exchange}.{i.market}.{i.symbol}" in references
            for i in result
        ):
            raise MarketDataError(
                "Ambiguous instrument reference; use exchange.market.instrument_type.symbol."
            )
        return result


async def iter_instruments(
    c: AsyncConnection[TupleRow],
    *,
    exchange: str | None = None,
    market: str | None = None,
    symbol: str | None = None,
    exchanges: list[str] | None = None,
    markets: list[str] | None = None,
    references: list[str] | None = None,
    active_only: bool = True,
    sync_id: int | None = None,
) -> AsyncIterator[StoredInstrument]:
    after = 0
    while page := await instruments(
        c,
        exchange,
        market,
        symbol=symbol,
        exchanges=exchanges,
        markets=markets,
        references=references,
        active_only=active_only,
        sync_id=sync_id,
        after_id=after,
        limit=1000,
    ):
        for item in page:
            yield item
        after = page[-1].id


async def save_observation(
    c: AsyncConnection[TupleRow],
    refresh_id: int,
    instrument_id: int,
    o: Observation,
    *,
    update_latest: bool = True,
) -> int:
    async with c.transaction():
        return await c.run(_observation, c.raw, refresh_id, instrument_id, o, update_latest)


async def save_observations(
    c: AsyncConnection[TupleRow], refresh_id: int, observations: list[tuple[int, Observation]]
) -> None:
    """Append evidence only. Publish the latest values after scope certification."""

    def insert() -> None:
        for instrument_id, observation in observations:
            _observation(c.raw, refresh_id, instrument_id, observation, False)

    async with c.transaction():
        await c.run(insert)


def _observation(
    c: sqlite3.Connection, refresh_id: int, instrument_id: int, o: Observation, update_latest: bool
) -> int:
    cur = _execute(
        c,
        """INSERT INTO catalog_metric_observations
        (refresh_id,instrument_id,fetched_at,source_observed_at,window_start,window_end,window_basis,
         base_unit,quote_unit,last_price,base_volume,quote_volume,contract_volume,turnover,turnover_unit,
         turnover_estimated,open_interest,open_interest_unit,funding_rate,mapping_version,raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
        (
            refresh_id,
            instrument_id,
            o.fetched_at,
            o.source_observed_at,
            o.window_start,
            o.window_end,
            o.window_basis,
            o.instrument.base,
            o.instrument.quote,
            o.last_price,
            o.base_volume,
            o.quote_volume,
            o.contract_volume,
            o.turnover,
            o.turnover_unit,
            o.turnover_estimated,
            o.open_interest,
            o.open_interest_unit,
            o.funding_rate,
            o.mapping_version,
            json_value(
                {
                    "ticker": o.raw,
                    "instrument_specification": o.instrument.model_dump(mode="json"),
                    "interpretation": o.interpretation,
                }
            ),
        ),
    )
    row = cur.fetchone()
    if row is None:
        raise MarketDataError("Observation was not persisted.")
    observation_id: int = row[0]
    if not update_latest:
        return observation_id
    _execute(
        c,
        """INSERT INTO catalog_instrument_metrics AS old
        (instrument_id,last_price,volume_24h_base,volume_24h_quote,volume_24h_contracts,turnover_24h,turnover_denomination,
         open_interest,funding_rate,measured_at,observation_id,turnover_estimated)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(instrument_id) DO UPDATE SET
         last_price=EXCLUDED.last_price,volume_24h_base=EXCLUDED.volume_24h_base,volume_24h_quote=EXCLUDED.volume_24h_quote,
         volume_24h_contracts=EXCLUDED.volume_24h_contracts,turnover_24h=EXCLUDED.turnover_24h,turnover_denomination=EXCLUDED.turnover_denomination,
         open_interest=EXCLUDED.open_interest,funding_rate=EXCLUDED.funding_rate,measured_at=EXCLUDED.measured_at,
         observation_id=EXCLUDED.observation_id,turnover_estimated=EXCLUDED.turnover_estimated,updated_at=utc_now()
        WHERE (old.measured_at,COALESCE((SELECT fetched_at FROM catalog_metric_observations WHERE id=old.observation_id),'-infinity')) <= (EXCLUDED.measured_at,?)""",
        (
            instrument_id,
            o.last_price,
            o.base_volume,
            o.quote_volume,
            o.contract_volume,
            o.turnover,
            o.turnover_unit,
            o.open_interest,
            o.funding_rate,
            o.window_end,
            observation_id,
            o.turnover_estimated,
            o.fetched_at,
        ),
    )
    return observation_id


async def browse(
    c: AsyncConnection[TupleRow],
    *,
    exchange: str | None = None,
    market: str | None = None,
    exchanges: list[str] | None = None,
    markets: list[str] | None = None,
    symbol: str | None = None,
    symbols: list[str] | None = None,
    base_asset: str | None = None,
    quote_asset: str | None = None,
    match: str | None = None,
    search: str | None = None,
    instrument_type: str | None = None,
    settlement_asset: str | None = None,
    status: str | None = None,
    active_only: bool = False,
    availability: str | None = None,
    freshness: str | None = None,
    turnover_denomination: str | None = None,
    min_turnover: Decimal | None = None,
    max_turnover: Decimal | None = None,
    limit: int = 50,
    sort: str | None = None,
    order: str | None = None,
    descending: bool | None = None,
    reference: str | None = None,
    offset: int = 0,
) -> list[dict[str, object]]:
    if not 1 <= limit <= 10001 or offset < 0:
        raise MarketDataError("Result limit must be 1..10001.")
    if (min_turnover is not None or max_turnover is not None) and not turnover_denomination:
        raise MarketDataError(
            "Specify a turnover denomination before filtering by turnover range."
        )
    if min_turnover is not None and max_turnover is not None and min_turnover > max_turnover:
        raise MarketDataError("Minimum turnover cannot exceed maximum turnover.")
    if freshness not in {None, "fresh", "stale", "missing"}:
        raise MarketDataError("Unknown freshness filter.")
    cleaned_symbols = [s.strip().upper() for s in symbols if s.strip()] if symbols else None
    if cleaned_symbols is not None and not cleaned_symbols:
        cleaned_symbols = None
    ordering = MARKETS.resolve(
        sort,
        order
        if order is not None
        else (None if descending is None else "desc" if descending else "asc"),
    )
    async with c.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT i.id,e.code AS exchange,i.instrument_type,i.market_category,i.symbol,
            CASE WHEN EXISTS(SELECT 1 FROM catalog_instruments other WHERE other.exchange_id=i.exchange_id AND other.market_category=i.market_category AND other.symbol=i.symbol AND other.id<>i.id)
            THEN e.code||'.'||i.market_category||'.'||i.instrument_type||'.'||i.symbol ELSE e.code||'.'||i.market_category||'.'||i.symbol END AS reference,i.status,
            i.launch_time_ns,i.expiry_ns,i.settlement_asset,s.tick_size,s.qty_step,s.min_qty,s.max_qty,s.min_notional,
            i.base_asset,i.quote_asset,s.quantity_type,s.contract_value,s.contract_value_asset,m.last_price,
            m.turnover_24h,m.turnover_denomination,m.turnover_estimated,m.volume_24h_base,m.volume_24h_quote,m.volume_24h_contracts,
            m.observation_id,m.open_interest,m.funding_rate,o.open_interest_unit,m.measured_at,o.source_observed_at,o.fetched_at,o.window_start,o.window_end,o.window_basis,o.mapping_version,
            o.raw_json->'interpretation' AS "interpretation [JSON_TEXT]",
            (o.fetched_at IS NULL OR o.fetched_at < utc_after(-3600000000)) AS "stale [BOOLEAN]"
            FROM catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id
            LEFT JOIN catalog_instrument_specs s ON s.instrument_id=i.id LEFT JOIN catalog_instrument_metrics m ON m.instrument_id=i.id
            LEFT JOIN catalog_metric_observations o ON o.id=m.observation_id
            WHERE i.instrument_type IN ('spot','perpetual','future') AND (? IS NULL OR e.code=?) AND (? IS NULL OR i.market_category=?)
              AND (? IS NULL OR e.code IN (SELECT value FROM json_each(?)))
              AND (? IS NULL OR i.market_category IN (SELECT value FROM json_each(?)))
              AND (? IS NULL OR i.symbol=?) AND (? IS NULL OR e.code||'.'||i.market_category||'.'||i.symbol=? OR e.code||'.'||i.market_category||'.'||i.instrument_type||'.'||i.symbol=?)
              AND (? IS NULL OR upper(i.symbol) IN (SELECT value FROM json_each(?)))
              AND (? IS NULL OR lower(i.base_asset)=lower(?))
              AND (? IS NULL OR lower(i.quote_asset)=lower(?))
              AND (? IS NULL OR i.symbol LIKE ? ESCAPE '!')
              AND (? IS NULL OR instr(lower(concat_ws(' ',e.code,i.symbol)),lower(?))>0)
              AND (? IS NULL OR i.instrument_type=?)
              AND (? IS NULL OR lower(i.settlement_asset)=lower(?))
              AND (? IS NULL OR i.status=?)
              AND (NOT ? OR (i.status IN ('active','TRADING','Trading','live','tradable','online') AND (i.expiry_ns IS NULL OR i.expiry_ns>unixepoch()*1000000000)))
              AND (? IS NULL OR (m.observation_id IS NOT NULL)=(?='available'))
              AND (? IS NULL OR (
                CASE WHEN ?='missing' THEN m.observation_id IS NULL
                     WHEN ?='stale' THEN (m.observation_id IS NOT NULL AND (o.fetched_at IS NULL OR o.fetched_at < utc_after(-3600000000)))
                     ELSE (m.observation_id IS NOT NULL AND o.fetched_at IS NOT NULL AND o.fetched_at >= utc_after(-3600000000))
                END))
              AND (? IS NULL OR upper(m.turnover_denomination)=upper(?))
              AND (? IS NULL OR (m.turnover_24h IS NOT NULL AND m.turnover_24h >= ?))
              AND (? IS NULL OR (m.turnover_24h IS NOT NULL AND m.turnover_24h <= ?))
            ORDER BY """
            + ordering.sql()
            + " LIMIT ? OFFSET ?",
            (
                exchange,
                exchange,
                market,
                market,
                exchanges,
                exchanges,
                markets,
                markets,
                symbol,
                symbol,
                reference,
                reference,
                reference,
                cleaned_symbols,
                cleaned_symbols,
                base_asset,
                base_asset,
                quote_asset,
                quote_asset,
                match,
                symbol_pattern(match),
                search,
                search,
                instrument_type,
                instrument_type,
                settlement_asset,
                settlement_asset,
                status,
                status,
                active_only,
                availability,
                availability,
                freshness,
                freshness,
                freshness,
                turnover_denomination,
                turnover_denomination,
                min_turnover,
                min_turnover,
                max_turnover,
                max_turnover,
                limit,
                offset,
            ),
        )
        result = list(await cur.fetchall())
        if reference and len(result) > 1:
            raise MarketDataError(
                "Ambiguous instrument reference; use exchange.market.instrument_type.symbol."
            )
        return result


async def publish_observations(
    c: AsyncConnection[TupleRow], refresh: int, exchange: str, market: str
) -> None:
    """Publish a scope's retained values only after all its endpoints succeed."""
    await c.execute(
        """INSERT INTO catalog_instrument_metrics AS old
        (instrument_id,last_price,volume_24h_base,volume_24h_quote,volume_24h_contracts,turnover_24h,turnover_denomination,open_interest,funding_rate,measured_at,observation_id,turnover_estimated)
        SELECT o.instrument_id,o.last_price,o.base_volume,o.quote_volume,o.contract_volume,o.turnover,o.turnover_unit,o.open_interest,o.funding_rate,o.window_end,o.id,o.turnover_estimated
        FROM catalog_metric_observations o JOIN catalog_instruments i ON i.id=o.instrument_id JOIN catalog_exchanges e ON e.id=i.exchange_id
        WHERE o.refresh_id=? AND e.code=? AND i.market_category=?
        ON CONFLICT(instrument_id) DO UPDATE SET last_price=EXCLUDED.last_price,volume_24h_base=EXCLUDED.volume_24h_base,
        volume_24h_quote=EXCLUDED.volume_24h_quote,volume_24h_contracts=EXCLUDED.volume_24h_contracts,turnover_24h=EXCLUDED.turnover_24h,
        turnover_denomination=EXCLUDED.turnover_denomination,open_interest=EXCLUDED.open_interest,funding_rate=EXCLUDED.funding_rate,
        measured_at=EXCLUDED.measured_at,observation_id=EXCLUDED.observation_id,turnover_estimated=EXCLUDED.turnover_estimated,updated_at=utc_now()
        WHERE (old.measured_at,COALESCE((SELECT fetched_at FROM catalog_metric_observations WHERE id=old.observation_id),'-infinity')) <=
        (EXCLUDED.measured_at,(SELECT fetched_at FROM catalog_metric_observations WHERE id=EXCLUDED.observation_id))""",
        (refresh, exchange, market),
    )
