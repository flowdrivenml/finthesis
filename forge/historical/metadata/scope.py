"""Indexed selection of registered remote inputs and their catalogue dependencies."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from forge.historical.archives.storage.acquire import root_key
from forge.historical.metadata.policy import native_family, valid_spec
from forge.shared.database.sqlite import AsyncConnection, TupleRow, dict_row
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

type Record = dict[str, Any]
type Connection = AsyncConnection[TupleRow]
type Request = tuple[str, str, str, str, str]


@dataclass(frozen=True)
class EnrichmentScope:
    """Intersect complete local IDs, market pairs, archive identities and UTC overlap."""

    markets: tuple[tuple[str, str], ...] = ()
    symbols: tuple[str, ...] = ()
    archive_ids: tuple[int, ...] | None = None
    start: datetime | None = None
    end: datetime | None = None

    def __post_init__(self) -> None:
        if self.archive_ids is not None and any(
            type(i) is not int or i <= 0 for i in self.archive_ids
        ):
            raise FinThesisError("Expected positive local archive identifiers.")
        if any(t is not None and t.utcoffset() is None for t in (self.start, self.end)):
            raise FinThesisError("Historical metadata bounds require time zones.")
        if self.start and self.end and self.start >= self.end:
            raise FinThesisError("Historical metadata interval must have a positive duration.")


async def records(c: Connection, query: str, args: Any = ()) -> list[Record]:
    async with c.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(query, args)
        result: list[Record] = []
        while page := await cursor.fetchmany(500):
            result.extend(page)
        return result


async def archives(
    c: Connection, paths: ProjectPaths, scope: EnrichmentScope | None
) -> list[Record]:
    """Read only fields required by enrichment. Exclude externally bound copies."""
    params: Record = {"root": root_key(paths.raw_dir)}
    joins = """historical_local_archives l JOIN historical_remote_archives r ON r.id=l.remote_archive_id
        JOIN catalog_exchanges e ON e.id=r.exchange_id"""
    conditions = ["l.storage_root_key=:root", "l.status='complete'"]
    if scope is not None:
        if scope.archive_ids is not None:
            if not scope.archive_ids:
                return []
            conditions.append("l.id IN (SELECT value FROM json_each(:ids))")
            params["ids"] = scope.archive_ids
        elif scope.markets:
            # Traverse the exchange/market index before joining local copies.
            joins = """json_each(:markets) p CROSS JOIN catalog_exchanges e
                CROSS JOIN historical_remote_archives r CROSS JOIN historical_local_archives l"""
            conditions.extend(
                [
                    "e.code=p.value->>0",
                    "r.exchange_id=e.id",
                    "r.scope_json->>'market_category'=p.value->>1",
                    "l.remote_archive_id=r.id",
                ]
            )
            params["markets"] = tuple(dict.fromkeys(scope.markets))
        elif not (scope.symbols or scope.start or scope.end):
            return []
        if scope.markets and scope.archive_ids is not None:
            conditions.append(
                "(e.code,r.scope_json->>'market_category') IN (SELECT value->>0,value->>1 FROM json_each(:markets))"
            )
            params["markets"] = tuple(dict.fromkeys(scope.markets))
        if scope.symbols:
            conditions.append(
                "r.scope_json->>'scope_identifier' IN (SELECT value FROM json_each(:symbols))"
            )
            params["symbols"] = scope.symbols
        if scope.start:
            conditions.append("r.end_at>:start")
            params["start"] = scope.start
        if scope.end:
            conditions.append("r.start_at<:end")
            params["end"] = scope.end
    return await records(
        c,
        """SELECT l.id,l.sha256,l.bytes_written,l.relative_path,e.code AS exchange,
            r.scope_json->>'instrument_type' AS instrument_type,
            r.scope_json->>'market_category' AS market_category,
            r.scope_json->>'scope_kind' AS scope_kind,
            r.scope_json->>'scope_identifier' AS scope_identifier,
            r.filename,r.data_type,r.start_at,r.end_at FROM """
        + joins
        + " WHERE "
        + " AND ".join(conditions)
        + " ORDER BY l.id",
        params,
    )


CATALOGUE = """SELECT i.*,e.code AS exchange,s.quantity_type,s.contract_value,s.contract_value_asset,
 s.tick_size,s.qty_step,s.min_qty,s.max_qty,s.min_notional,s.fetched_at AS observed_at,
 raw.id AS api_id,raw.raw_json AS raw,raw.id AS observation_order
 FROM catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id
 LEFT JOIN catalog_instrument_specs s ON s.instrument_id=i.id
 LEFT JOIN catalog_instrument_api_raw raw ON raw.id=(SELECT id FROM catalog_instrument_api_raw WHERE instrument_id=i.id ORDER BY fetched_at DESC,id DESC LIMIT 1)"""

# The unique catalogue identity index serves exact instruments and prefix ranges.
IDENTITIES = """SELECT i.id FROM json_each(?) k CROSS JOIN catalog_exchanges e
    CROSS JOIN catalog_instruments i
    WHERE e.code=k.value->>0 AND i.exchange_id=e.id
    AND i.instrument_type=k.value->>1 AND i.market_category=k.value->>2 AND """


def request(row: Record) -> Request:
    return (
        row["exchange"],
        row["instrument_type"],
        row["market_category"],
        row["scope_kind"],
        row["scope_identifier"],
    )


def matches(key: Request, row: Record) -> bool:
    exchange, kind, market, mode, symbol = key
    if (exchange, kind, market) != (
        row["exchange"],
        row["instrument_type"],
        row["market_category"],
    ):
        return False
    if mode == "family":
        return native_family(row) == symbol
    if mode != "instrument":
        return False
    return row["symbol"] == symbol or (
        (exchange, kind) == ("bitget", "spot")
        and f"{row['base_asset']}/{row['quote_asset']}".upper() == symbol.upper()
    )


async def catalogue(c: Connection, keys: set[Request] | None) -> list[Record]:
    if keys is None:
        return await records(c, CATALOGUE + " ORDER BY i.id")
    exact = [k for k in keys if k[3] == "instrument"]
    families = {k for k in keys if k[3] == "family"}
    pairs = [k for k in exact if k[:2] == ("bitget", "spot") and "/" in k[4]]
    queries: list[str] = []
    args: list[Any] = []
    if exact:
        queries.append(IDENTITIES + "i.symbol=k.value->>4")
        args.append(exact)
    if pairs:
        queries.append(IDENTITIES + "lower(i.base_asset||'/'||i.quote_asset)=lower(k.value->>4)")
        args.append(pairs)
    if families:
        # Legacy native names use '-' or '_' before the contract suffix.
        for separator, limit in (("-", "."), ("_", "`")):
            queries.append(IDENTITIES + "i.symbol>=(k.value->>4)||? AND i.symbol<(k.value->>4)||?")
            args.extend((sorted(families), separator, limit))
        queries.append("""SELECT a.instrument_id FROM json_each(?) k CROSS JOIN catalog_instrument_api_raw a
            JOIN catalog_instruments i ON i.id=a.instrument_id JOIN catalog_exchanges e ON e.id=i.exchange_id
            WHERE a.raw_json->>'instFamily'=k.value->>4 AND e.code=k.value->>0
                AND i.instrument_type=k.value->>1 AND i.market_category=k.value->>2""")
        args.append(sorted(families))
    if not queries:
        return []
    rows = await records(
        c, CATALOGUE + " WHERE i.id IN (" + " UNION ".join(queries) + ") ORDER BY i.id", args
    )
    if not families:
        return rows
    # A previous observation may name a different family than the latest one.
    return [
        r
        for r in rows
        if (r["exchange"], r["instrument_type"], r["market_category"], "family", native_family(r))
        in families
        or (r["exchange"], r["instrument_type"], r["market_category"], "instrument", r["symbol"])
        in keys
        or any(matches(k, r) for k in pairs)
    ]


async def references(c: Connection, rows: list[Record], requested: set[Request]) -> list[Record]:
    """Only incomplete BTC derivatives may borrow same-family specification fields."""
    required: set[Request] = set()
    for r in rows:
        if (
            r["instrument_type"] in {"future", "option"}
            and r["base_asset"] == "BTC"
            and valid_spec(r)
            and (name := native_family(r))
        ):
            required.add(
                (r["exchange"], r["instrument_type"], r["market_category"], "family", name)
            )
    selected = {r["id"] for r in rows}
    return [r for r in await catalogue(c, required - requested) if r["id"] not in selected]
