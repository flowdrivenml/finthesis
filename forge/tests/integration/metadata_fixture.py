"""Synthetic exchange identities and archive records for isolated SQLite tests."""

from datetime import UTC, datetime, timedelta

from forge.historical.archives.storage.acquire import root_key
from forge.historical.metadata.scope import Connection, Request
from forge.shared.paths import ProjectPaths

BYBIT: Request = ("bybit", "perpetual", "linear", "instrument", "BTCUSDT")
BASE = datetime(2026, 10, 27, tzinfo=UTC)
DAY = timedelta(days=1)


async def archive(
    c: Connection, paths: ProjectPaths, request: Request, *, day: int = 0, stream: str = "trades"
) -> int:
    venue, kind, market, mode, symbol = request
    scope = {
        "instrument_type": kind,
        "market_category": market,
        "scope_kind": mode,
        "scope_identifier": symbol,
    }
    name = f"{symbol}-{day}-{stream}.gz"
    await c.execute(
        """INSERT INTO historical_raw_objects(exchange_id,scope_key,scope_json,data_type,
           source_object_key,filename,start_at,end_at)
        VALUES((SELECT id FROM catalog_exchanges WHERE code=?),?,?,?,?,?,?,?)""",
        (venue, symbol, scope, stream, name, name, BASE + DAY * day, BASE + DAY * (day + 1)),
    )
    row = await (
        await c.execute(
            """INSERT INTO historical_local_archives(remote_archive_id,storage_root_key,relative_path,
        status,bytes_written,sha256,downloaded_at)
        VALUES(last_insert_rowid(),?,?,'complete',1,?,utc_now()) RETURNING id""",
            (root_key(paths.raw_dir), venue + "/" + name, "a" * 64),
        )
    ).fetchone()
    assert row
    return int(row[0])


async def instrument(c: Connection, request: Request, tick: str | None = "0.1") -> int:
    venue, kind, market, _, symbol = request
    row = await (
        await c.execute(
            """INSERT INTO catalog_instruments(exchange_id,instrument_type,market_category,
        symbol,base_asset,quote_asset,settlement_asset)
        VALUES((SELECT id FROM catalog_exchanges WHERE code=?),?,?,?,'BTC','USDT','USDT') RETURNING id""",
            (venue, kind, market, symbol),
        )
    ).fetchone()
    assert row
    if tick:
        await c.execute(
            """INSERT INTO catalog_instrument_specs(instrument_id,quantity_type,tick_size,fetched_at)
            VALUES(?,'base',?,utc_now())""",
            (row[0], tick),
        )
    return int(row[0])
