"""Measure retained catalogue enrichment in a disposable testing registry.

Run from the checkout with forge/.venv/bin/python scripts/benchmark_metadata.py.
Use --full to measure intentional full-registry enrichment.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
import tracemalloc
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any
from unittest.mock import patch

import httpx

from forge.historical.archives.storage.acquire import root_key
from forge.historical.metadata import service
from forge.shared.database.connection import database_connection, database_environment
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.sqlite import (
    AsyncConnection,
    AsyncCursor,
    TupleRow,
    parameters,
)
from forge.shared.paths import ProjectPaths


async def seed(c: AsyncConnection[TupleRow], paths: ProjectPaths, count: int) -> None:
    async with c.transaction():
        await c.execute(
            """WITH RECURSIVE seq(n) AS (SELECT 0 UNION ALL SELECT n+1 FROM seq WHERE n<?)
            INSERT INTO catalog_instruments(exchange_id,symbol,instrument_type,market_category,
                base_asset,quote_asset,settlement_asset)
            SELECT (SELECT id FROM catalog_exchanges WHERE code='bybit'),
                CASE WHEN n=0 THEN 'BTCUSDT' WHEN n<=868 THEN 'T'||n||'USDT-25DEC26'
                     ELSE 'T'||n||'USDT' END,
                CASE WHEN n BETWEEN 1 AND 868 THEN 'future' ELSE 'perpetual' END,
                'linear',CASE WHEN n=0 THEN 'BTC' ELSE 'T'||n END,'USDT','USDT' FROM seq""",
            (count,),
        )
        await c.execute(
            """INSERT INTO catalog_instrument_specs(instrument_id,quantity_type,tick_size,fetched_at)
            SELECT id,'base','0.10','2026-11-05T00:00:00Z' FROM catalog_instruments"""
        )
        await c.execute(
            """INSERT INTO catalog_instrument_api_raw(instrument_id,fetched_at,raw_json)
            SELECT id,'2026-11-05T00:00:00Z',json_object('symbol',symbol) FROM catalog_instruments"""
        )
        for day in range(27, 30):
            start = datetime(2026, 10, day, tzinfo=UTC)
            for stream in ("trades", "order_book_l2"):
                filename = f"{stream}-{day}.gz"
                await c.execute(
                    """INSERT INTO historical_raw_objects(exchange_id,scope_key,scope_json,data_type,
                        source_object_key,filename,start_at,end_at)
                    VALUES((SELECT id FROM catalog_exchanges WHERE code='bybit'),'example',
                        '{"instrument_type":"perpetual","market_category":"linear","scope_kind":"instrument","scope_identifier":"BTCUSDT"}',?,?,?,?,?)""",
                    (stream, filename, filename, start, start + timedelta(days=1)),
                )
                await c.execute(
                    """INSERT INTO historical_local_archives(remote_archive_id,storage_root_key,relative_path,
                    status,bytes_written,sha256,downloaded_at)
                    VALUES(last_insert_rowid(),?,?,'complete',1,?,utc_now())""",
                    (root_key(paths.raw_dir), filename, "a" * 64),
                )


async def sample(
    c: AsyncConnection[TupleRow],
    paths: ProjectPaths,
    full: bool,
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    execute = AsyncCursor[Any].execute
    fetch = AsyncCursor[Any].fetchmany

    async def trace(
        cursor: AsyncCursor[Any],
        query: str,
        *args: Any,
    ) -> AsyncCursor[Any]:
        counts[query.split()[0].upper()] += 1
        return await execute(cursor, query, *args)

    async def rows(cursor: AsyncCursor[Any], size: int) -> list[Any]:
        page = await fetch(cursor, size)
        if page and "evidence_kind" in page[0]:
            counts["evidence"] += len(page)
        return page

    options: dict[str, Any] = {}
    if not full:
        from forge.historical.metadata.scope import EnrichmentScope

        options["scope"] = EnrichmentScope(markets=(("bybit", "linear"),))
    initial = c.raw.total_changes
    with (
        patch.object(AsyncCursor, "execute", trace),
        patch.object(AsyncCursor, "fetchmany", rows),
        patch.object(
            httpx.AsyncClient, "send", side_effect=AssertionError("network request")
        ) as request,
    ):
        tracemalloc.start()
        start = perf_counter()
        report = await service.enrich(c, paths, **options)
        elapsed = perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert report["normalization_readiness"]["eligible_archives"] == 6
    row = await (
        await c.execute("""SELECT fingerprint FROM historical_specification_evidence s
        JOIN historical_instrument_authority a USING(namespace,instrument_id)
        WHERE a.identity_key='bybit/perpetual/linear/BTCUSDT' ORDER BY s.id DESC LIMIT 1""")
    ).fetchone()
    assert row
    return {
        "elapsed_seconds": round(elapsed, 4),
        "peak_python_bytes": peak,
        "read_queries": counts["SELECT"] + counts["WITH"],
        "write_queries": counts["INSERT"] + counts["UPDATE"] + counts["DELETE"],
        "rows_changed": c.raw.total_changes - initial,
        "requests": request.call_count,
        "spec_evidence_rows_read": counts["evidence"],
        "instruments": report.get(
            "catalogue_examined", sum(report["concrete_instruments"].values())
        ),
        "specifications": report["concrete_instruments"],
        "archives": report["normalization_readiness"],
        "families": report["instrument_families"]["discovered"],
        "BTCUSDT_fingerprint": row[0],
    }


async def explain(c: AsyncConnection[TupleRow], paths: ProjectPaths) -> None:
    from forge.historical.metadata.repository import load_evidence
    from forge.historical.metadata.scope import EnrichmentScope, archives, catalogue

    execute = AsyncCursor[Any].execute

    async def trace(
        cursor: AsyncCursor[Any],
        query: str,
        *args: Any,
    ) -> AsyncCursor[Any]:
        plan = c.raw.execute("EXPLAIN QUERY PLAN " + query, parameters(*args))
        print(json.dumps({"plan": [row[3] for row in plan]}))
        return await execute(cursor, query, *args)

    with patch.object(AsyncCursor, "execute", trace):
        await archives(
            c,
            paths,
            EnrichmentScope(markets=(("bybit", "linear"),), symbols=("BTCUSDT",)),
        )
        await archives(c, paths, EnrichmentScope(archive_ids=(1, 2, 3, 4, 5, 6)))
        await catalogue(c, {("bybit", "perpetual", "linear", "instrument", "BTCUSDT")})
        await catalogue(c, {("bybit", "future", "linear", "family", "T1USDT")})
        await load_evidence(c, [1])


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true")
    parser.add_argument(
        "--explain",
        action="store_true",
        help="Print targeted query plans after measurement.",
    )
    parser.add_argument("--unrelated", type=int, default=16139)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory, database_environment(testing=True):
        root = Path(directory)
        paths = ProjectPaths(root, root / "data")
        dsn = str(root / "finthesis_test.sqlite3")
        migrate_testing_database(dsn=dsn)
        async with database_connection(dsn) as c:
            await seed(c, paths, args.unrelated)
            for run in ("cold", "repeat"):
                print(json.dumps({run: await sample(c, paths, args.full)}), flush=True)
            if args.explain:
                await explain(c, paths)


if __name__ == "__main__":
    asyncio.run(main())
