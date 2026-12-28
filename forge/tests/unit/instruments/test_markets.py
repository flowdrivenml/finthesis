"""Markets other than crypto, and old files that do not say which they are."""

import asyncio
from pathlib import Path

import polars as pl
import pytest

from forge.instruments import query, store
from forge.instruments.follows import follows

from .exchange_answers import NOW, run

NEW = ("market", "name", "country", "listed_in_country", "mic", "currency", "company_key")


def test_a_file_from_before_markets_opens_as_crypto(tmp_path: Path) -> None:
    asyncio.run(run(tmp_path, "bybit"))
    path = store.path_of(tmp_path, "bybit")
    old = pl.read_parquet(path).drop(*NEW, "exchange_name", "sector", "industry", "category")
    old.drop("isin", "figi").write_parquet(path)
    table = query.table(tmp_path)
    assert table.height == old.height > 0
    assert set(table["market"]) == {"crypto"} and table["country"].null_count() == table.height

    # Refreshing it again finds no change only because of the new columns.
    before = query.table(tmp_path, history=True).height
    asyncio.run(run(tmp_path, "bybit", now=NOW + 10**9))
    assert query.table(tmp_path, history=True).height == before
    assert set(pl.read_parquet(path)["market"]) == {"crypto"}


@pytest.mark.parametrize(
    ("exchange", "record", "expected"),
    [
        ("bybit", {"symbolType": "stock"}, "a stock"),
        ("okx", {"instCategory": "4"}, "a commodity"),
        ("binance", {"underlyingType": "KR_EQUITY"}, "a stock"),
        ("binance", {"underlyingType": "COIN"}, None),
        # A name that looks like a share is not the exchange saying so.
        ("hyperliquid", {"name": "AAPL"}, None),
        ("kraken", {"symbolType": "stock"}, None),
    ],
)
def test_follows_only_what_the_exchange_says(
    exchange: str, record: dict[str, str], expected: str | None
) -> None:
    assert follows(exchange, record) == expected
