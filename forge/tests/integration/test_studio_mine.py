"""Bookmarks, "With my data" and the views of the Instruments page. Nobody is asked."""

import asyncio
from pathlib import Path

import httpx
import polars as pl
import pytest
from fastapi import FastAPI

from forge.datastore.store import Store
from forge.instruments import finance_database, store
from forge.instruments.bookmarks import Bookmarks
from forge.startup.context import ApplicationContext
from forge.studio import instruments
from forge.tests.integration.test_studio_my_rows import context, put
from forge.tests.unit.instruments import exchange_answers
from forge.tests.unit.instruments.list_samples import SEVEN, parquet

# Deribit is one of the examples here, so it is switched on for these pretend answers.
pytestmark = pytest.mark.usefixtures("deribit_on")

__all__ = ["context"]


@pytest.fixture
def client(context: ApplicationContext) -> httpx.AsyncClient:
    root = context.paths.data_root
    asyncio.run(exchange_answers.run(root, "binance", "bybit", "gateio", "hyperliquid", "deribit"))
    table = finance_database.convert("stocks", parquet(SEVEN))
    merged, _ = finance_database.merge(pl.DataFrame(schema=store.SCHEMA), table, 1)
    store.write_table(finance_database.path_of(root, "stocks"), merged, {"updated": "2026-01-01"})
    app = FastAPI()
    app.include_router(instruments.router(context, instruments.Refreshes(context)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def key(exchange: str, section: str, symbol: str, saved: bool = True) -> dict[str, object]:
    return {"exchange": exchange, "section": section, "symbol": symbol, "saved": saved}


@pytest.mark.anyio
async def test_a_bookmark_is_one_market_of_one_exchange(client: httpx.AsyncClient) -> None:
    for exchange, section in (("binance", "spot"), ("bybit", "linear")):
        await client.post("/instruments/saved", json=key(exchange, section, "BTCUSDT"))
    listed = (await client.get("/instruments", params={"view": "saved"})).json()
    found = {(r["exchange"], r["section"], r["symbol"]) for r in listed["rows"]}
    # Not the same symbol in Binance's futures or Bybit's spot market.
    assert found == {("binance", "spot", "BTCUSDT"), ("bybit", "linear", "BTCUSDT")}
    only = (await client.get("/instruments", params={"view": "saved", "exchange": "bybit"})).json()
    assert only["total"] == 1
    left = await client.post("/instruments/saved", json=key("bybit", "linear", "BTCUSDT", False))
    assert [one["exchange"] for one in left.json()] == ["binance"]
    refused = await client.post("/instruments/saved", json=key("bybit", "linear", "NOSUCH"))
    assert refused.status_code == 409


@pytest.mark.anyio
async def test_a_delisted_bookmark_stays_and_says_so(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    await client.post("/instruments/saved", json=key("hyperliquid", "perp", "MATIC"))
    listed = (await client.get("/instruments", params={"view": "saved"})).json()
    assert [(row["symbol"], row["status"]) for row in listed["rows"]] == [("MATIC", "delisted")]
    # One that is not in the list at all any more is still named.
    marks = Bookmarks(context.paths.data_root, testing=True)
    marks.change(("binance", "spot", "OLDCOIN"), "OLD/COIN")
    saved = (await client.get("/instruments/mine")).json()["saved"]
    assert [(one["name"], one["gone"]) for one in saved] == [
        ("OLD/COIN", True),
        ("MATIC/USD", True),
    ]
    marks.path.write_text("not json")
    assert (await client.get("/instruments/mine")).json()["saved"] == []


@pytest.mark.anyio
async def test_with_my_data_never_goes_by_a_similar_name(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    data = Store(context.paths, testing=True)
    spot = {"id": "binance:spot:BTCUSDT", "symbol": "BTCUSDT", "instrument": "spot"}
    put(data, "binance/spot/btcusdt/trades", "2026-01-01", market=spot)
    share = {"id": "alpaca:stock:AAPL", "symbol": "AAPL", "instrument": "stock"}
    put(data, "alpaca/stock/aapl/bars-1d", "2026-01-01", source="alpaca", market=share)
    # Recorded by CryptoHFTData, whose name for this market is another one.
    theirs = {"id": "cryptohftdata:bybit:BTCUSDT", "symbol": "BTCUSDT", "instrument": "perpetual"}
    put(
        *(data, "cryptohftdata/bybit/btcusdt/liquidations", "2026-01-01"),
        source="cryptohftdata",
        market=theirs,
    )
    here = (await client.get("/instruments/mine")).json()["here"]
    assert [(one["exchange"], one["section"], one["symbol"]) for one in here] == [
        ("binance", "spot", "BTCUSDT"),
        ("bybit", "linear", "BTCUSDT"),
        ("stocks", "", "AAPL"),
    ]
    listed = (await client.get("/instruments", params={"view": "mine"})).json()
    assert listed["total"] == 2
    shares = (await client.get("/instruments/markets/stocks", params={"view": "mine"})).json()
    assert [(row["symbol"], row["data"]) for row in shares["rows"]] == [("AAPL", "order")]


@pytest.mark.anyio
async def test_each_row_says_how_data_can_be_had(client: httpx.AsyncClient) -> None:
    listed = (await client.get("/instruments", params={"status": "any"})).json()
    how = {(r["exchange"], r["section"]): r["data"] for r in listed["rows"] if r["symbol"]}
    assert how["binance", "spot"] == "order" and how["gateio", "spot"] == "order"
    assert how["hyperliquid", "perp"] == "page" and how["deribit", "spot"] == "none"
    shares = (await client.get("/instruments/markets/stocks")).json()
    assert {row["symbol"]: row["data"] for row in shares["rows"]}["7203.T"] == "page"


def test_the_file_is_the_persons_own(tmp_path: Path) -> None:
    Bookmarks(tmp_path, testing=True).change(("binance", "spot", "BTCUSDT"), "BTC/USDT")
    # Studio's tests never write into the real list.
    assert Bookmarks(tmp_path).every() == {}
