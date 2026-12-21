"""Resolve the narrowest market catalogue prerequisite for a historical operation."""

from collections import Counter, defaultdict
from datetime import datetime

import httpx

from forge.historical.metadata.policy import (
    NAMESPACE,
    compatible_reference,
    identity_key,
    native_family,
    select_evidence,
    valid_spec,
)
from forge.historical.metadata.repository import covers, load_evidence
from forge.historical.metadata.scope import (
    Connection,
    Record,
    Request,
    catalogue,
    records,
    references,
)
from forge.markets.capabilities import SCOPES
from forge.markets.models import array, obj
from forge.markets.service import collect
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_connection, pinned_registry, registry_id


async def available(
    c: Connection, requests: set[Request], start: datetime | None, end: datetime | None
) -> set[Request]:
    """Accept usable retained catalogue rows or interval-covering immutable evidence."""
    rows = await catalogue(c, requests)
    incomplete = {identity_key(row) for row in rows if valid_spec(row)}
    candidates: dict[tuple[str, str, str, str], list[Record]] = defaultdict(list)
    if incomplete:
        for candidate in rows + await references(c, rows, requests):
            if candidate["base_asset"] == "BTC" and (family := native_family(candidate)):
                candidates[
                    candidate["exchange"],
                    candidate["instrument_type"],
                    candidate["market_category"],
                    family,
                ].append(candidate)
    authority = (
        {
            r["identity_key"]: r["instrument_id"]
            for r in await records(
                c,
                """SELECT identity_key,instrument_id FROM historical_instrument_authority
        WHERE namespace=? AND identity_key IN (SELECT value FROM json_each(?))""",
                (NAMESPACE, sorted(incomplete)),
            )
        }
        if incomplete
        else {}
    )
    evidence = await load_evidence(c, list(authority.values()))
    ready: set[Request] = set()
    for row in rows:
        key = identity_key(row)
        exchange, kind, market = row["exchange"], row["instrument_type"], row["market_category"]
        if key in incomplete:
            try:
                retained = select_evidence(
                    [r for r in evidence.get(authority.get(key, -1), []) if covers(r, start, end)]
                )
            except ValueError:
                # A conflicting explicit declaration cannot be resolved by a provider refresh.
                # Preserve the local conflict for the archive-level evidence check.
                pass
            else:
                if (not retained or valid_spec(retained["definition"])) and not any(
                    compatible_reference(row, r)
                    for r in candidates.get((exchange, kind, market, native_family(row) or ""), [])
                ):
                    continue
        ready.add((exchange, kind, market, "instrument", row["symbol"]))
        if family := native_family(row):
            ready.add((exchange, kind, market, "family", family))
        if (exchange, kind) == ("bitget", "spot"):
            ready.add(
                (
                    exchange,
                    kind,
                    market,
                    "instrument",
                    f"{row['base_asset']}/{row['quote_asset']}".upper(),
                )
            )
    return {
        k
        for k in requests
        if k in ready or (k[:2] == ("bitget", "spot") and (*k[:4], k[4].upper()) in ready)
    }


async def ensure_catalogue(
    dsn: str,
    settings: HttpSettings,
    *,
    scopes: list[Request],
    allow_network: bool,
    start: datetime | None = None,
    end: datetime | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, object]:
    """Check selected historical inputs. Only execution may request missing market metadata.

    Scopes contain exchange, instrument type, market, scope kind and native identifier.
    This does not certify historical applicability. Enrichment checks actual archive
    intervals and evidence after acquisition.
    """
    targets = set(scopes)
    supported = {k for k in targets if (k[0], k[2]) in SCOPES and k[3] in ("instrument", "family")}
    async with database_connection(dsn) as c:
        identity = await registry_id(c)
        ready = await available(c, supported, start, end)
    need = supported - ready
    markets = {(k[0], k[2]) for k in need}
    fetched: set[Request] = set()
    failures: dict[tuple[str, str], str] = {}
    cancelled = False
    if allow_network and markets:
        # A provider may expose a whole market per response. Fetch the union
        # of requested pairs once, without a Cartesian product of scopes.
        with pinned_registry(identity):
            result = await collect(
                dsn,
                settings,
                metadata=True,
                transport=transport,
                skip_scopes=frozenset(s for s in SCOPES if s not in markets),
            )
            cancelled = result["status"] == "cancelled"
            for item in array(result["sources"]):
                source = obj(item)
                if source["status"] != "complete":
                    failures[(str(source["exchange"]), str(source["market"]))] = str(
                        source.get("error", source["status"])
                    )
            async with database_connection(dsn) as c:
                fetched = await available(c, need, start, end)
    details: list[dict[str, object]] = []
    counts: Counter[str] = Counter()
    for key in sorted(targets):
        exchange, kind, market, mode, symbol = key
        error = None
        if key not in supported:
            decision = "skipped"
            error = "No public market collection for this scope."
        elif key in ready:
            decision = "reused"
        elif (exchange, market) in failures:
            decision = "failed"
            error = failures[exchange, market]
        elif key in fetched:
            decision = "fetched"
        else:
            decision = "unresolved"
            error = (
                "No usable retained catalogue metadata. Provider access disabled."
                if not allow_network
                else "The provider supplied no usable matching instrument."
            )
        counts[decision] += 1
        if len(details) < 100:
            details.append(
                {
                    "exchange": exchange,
                    "instrument_type": kind,
                    "market": market,
                    "scope_kind": mode,
                    "identifier": symbol,
                    "decision": decision,
                    **({"diagnostic": error} if error else {}),
                }
            )
    return {
        "status": "cancelled"
        if cancelled
        else "partial"
        if counts["failed"] or counts["unresolved"]
        else "complete",
        "scopes": details,
        "counts": dict(counts),
        "omitted": len(targets) - len(details),
    }
