"""Each exchange's names, types, coins, steps, dates, units and status, from real answers."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from forge.instruments import instruments

from .exchange_answers import run

D = Decimal


async def fetched(root: Path, exchange: str) -> pl.DataFrame:
    result = (await run(root, exchange))[exchange]
    assert result.ok, result
    assert not any(section.skipped for section in result.sections)
    return instruments(data_root=root, exchange=exchange)


def one(found: pl.DataFrame, section: str, symbol: str) -> dict[str, Any]:
    rows = found.filter(pl.col("section") == section, pl.col("symbol") == symbol)
    assert rows.height == 1, (section, symbol, found.select("section", "symbol"))
    return rows.to_dicts()[0]


def first(found: pl.DataFrame, *wanted: pl.Expr) -> dict[str, Any]:
    return found.filter(*wanted).to_dicts()[0]


@pytest.mark.asyncio
async def test_binance(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "binance")
    spot = one(found, "spot", "BTCUSDT")
    assert (spot["type"], spot["settle"], spot["status"]) == ("spot", None, "trading")
    assert spot["price_step"] == D("0.01") and spot["smallest_order_value"] > 0
    assert first(found, pl.col("section") == "spot", pl.col("status") == "paused")

    usdm = one(found, "usdm", "BTCUSDT")
    assert (usdm["type"], usdm["settle"], usdm["price_step"]) == ("perpetual", "USDT", D("0.1"))
    # The year 2100 is how Binance writes "never expires".
    assert usdm["expires"] is None and usdm["listed"].year == 2019
    assert usdm["max_leverage"] is None and usdm["contract_size"] is None
    assert one(found, "usdm", "1000PEPEUSDT")["coin"] == "PEPE"
    stocks = first(found, pl.col("everything").str.contains("TRADIFI_PERPETUAL"))
    assert stocks["type"] == "perpetual"
    quarter = first(found, pl.col("section") == "usdm", pl.col("type") == "future")
    assert quarter["expires"].year >= 2026

    coinm = one(found, "coinm", "BTCUSD_PERP")
    assert (coinm["settle"], coinm["contract_size"], coinm["contract_size_unit"]) == (
        "BTC",
        100,
        "USD",
    )
    assert coinm["status"] == "trading" and coinm["type"] == "perpetual"

    call = first(found, pl.col("section") == "option", pl.col("option") == "call")
    assert (call["base"], call["quote"], call["settle"]) == ("BTC", "USDT", "USDT")
    assert call["strike"] > 0 and call["expires"] and call["contract_size"] == 1
    # What moves with the market is not kept.
    assert "maxPrice" not in call["everything"] and "tickSize" in call["everything"]


@pytest.mark.asyncio
async def test_okx(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "okx")
    assert one(found, "SPOT", "BTC-USDT")["quote"] == "USDT"
    swap = one(found, "SWAP", "BTC-USDT-SWAP")
    # A contract of 0.01 BTC, with its coins read from the underlying.
    assert (swap["base"], swap["quote"], swap["settle"]) == ("BTC", "USDT", "USDT")
    assert (swap["contract_size"], swap["contract_size_unit"]) == (D("0.01"), "BTC")
    assert swap["type"] == "perpetual" and swap["max_leverage"] >= 100 and swap["expires"] is None
    inverse = one(found, "SWAP", "BTC-USD-SWAP")
    assert (inverse["settle"], inverse["contract_size"], inverse["contract_size_unit"]) == (
        "BTC",
        100,
        "USD",
    )
    assert found.filter(pl.col("type") == "future")["expires"].null_count() == 0
    call = first(found, pl.col("option") == "call")
    assert (call["base"], call["strike"] > 0, call["contract_size_unit"]) == ("BTC", True, "BTC")
    assert call["contract_size"] == D("0.01")
    assert found.filter(pl.col("type") == "option").height == 2


@pytest.mark.asyncio
async def test_bitget(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "bitget")
    spot = one(found, "SPOT", "BTCUSDT")
    # Two decimal places; a smallest order of zero means none is given.
    assert spot["price_step"] == D("0.01") and spot["smallest_order"] is None
    assert spot["settle"] is None and spot["status"] == "trading"
    assert first(found, pl.col("status") == "paused")
    perp = one(found, "USDT-FUTURES", "BTCUSDT")
    assert (perp["type"], perp["settle"], perp["funding_hours"]) == ("perpetual", "USDT", 8)
    assert (perp["maker_fee"], perp["taker_fee"]) == (D("0.0002"), D("0.0006"))
    assert perp["listed"] is None and perp["delisted"] is None and perp["expires"] is None
    assert one(found, "USDC-FUTURES", "BTCPERP")["settle"] == "USDC"
    assert one(found, "COIN-FUTURES", "BTCUSD_CM")["settle"] == "BTC"
    delivery = first(found, pl.col("type") == "future")
    assert delivery["section"] == "COIN-FUTURES" and delivery["expires"]


@pytest.mark.asyncio
async def test_gateio(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "gateio")
    spot = one(found, "spot", "BTC_USDT")
    # Spot fees arrive in percent, and times in seconds.
    assert spot["taker_fee"] == D("0.002") and spot["listed"] is None
    assert one(found, "spot", "ALEPH_USDT")["listed"].year == 2020
    assert first(found, pl.col("section") == "spot", pl.col("status") == "paused")
    perp = one(found, "futures_usdt", "BTC_USDT")
    assert (perp["settle"], perp["funding_hours"], perp["size_step"]) == ("USDT", 8, 1)
    assert perp["type"] == "perpetual" and perp["contract_size"] > 0
    for live in ("last_price", "mark_price", "funding_rate", "long_users", "trade_id"):
        assert f'"{live}"' not in perp["everything"]
    inverse = one(found, "futures_btc", "BTC_USD")
    assert inverse["settle"] == "BTC" and inverse["contract_size"] is None
    delivery = first(found, pl.col("section") == "delivery_usdt")
    assert delivery["type"] == "future" and delivery["expires"] > datetime(2026, 12, 27, tzinfo=UTC)
    assert delivery["status"] == "trading" and "basis_value" not in delivery["everything"]
    options = found.filter(pl.col("section") == "options")
    assert set(options["option"]) == {"call", "put"} and options["strike"].min() > 0  # type: ignore[operator]
    assert options["contract_size"][0] == D("0.01") and "bid1_price" not in options["everything"][0]


@pytest.mark.asyncio
async def test_exchanges_share_coins_and_keep_their_own_symbols(tmp_path: Path) -> None:
    await run(tmp_path, "binance", "bybit", "okx", "bitget", "gateio")
    perpetuals = instruments(data_root=tmp_path, type="perpetual").filter(
        pl.col("coin") == "BTC", pl.col("quote") == "USDT"
    )
    assert sorted(set(perpetuals["exchange"])) == ["binance", "bitget", "bybit", "gateio", "okx"]


@pytest.mark.asyncio
async def test_hyperliquid(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "hyperliquid")
    btc = one(found, "perp", "BTC")
    assert (btc["type"], btc["status"], btc["quote"], btc["settle"]) == (
        "perpetual",
        "trading",
        "USD",
        "USDC",
    )
    assert btc["size_step"] == D("0.00001") and btc["max_leverage"] == 40
    # There is no fixed price step, and none is worked out.
    assert btc["price_step"] is None
    thousand = one(found, "perp", "kPEPE")
    assert (thousand["coin"], thousand["coin_multiplier"]) == ("PEPE", 1000)
    assert first(found, pl.col("status") == "delisted")
    other = first(found, pl.col("section") == "perp:xyz")
    assert other["symbol"].startswith("xyz:") and other["base"] == other["symbol"][4:]
    purr = one(found, "spot", "PURR/USDC")
    assert (purr["base"], purr["quote"], purr["status"]) == ("PURR", "USDC", None)
    numbered = first(found, pl.col("symbol").str.starts_with("@"))
    assert numbered["base"] and not numbered["base"].startswith("@")


@pytest.mark.asyncio
async def test_hyperliquid_dex_names_that_fail_keep_the_rest(tmp_path: Path) -> None:
    def change(name: str) -> int | None:
        return 500 if name == "hl_perpDexs" else None

    result = (await run(tmp_path, "hyperliquid", change=change))["hyperliquid"]
    assert {s.section: s.ok for s in result.sections} == {
        "perp": True,
        "spot": True,
        "perp:*": False,
    }


@pytest.mark.usefixtures("deribit_on")
@pytest.mark.asyncio
async def test_deribit(tmp_path: Path) -> None:
    found = await fetched(tmp_path, "deribit")
    inverse = one(found, "future", "BTC-PERPETUAL")
    assert (inverse["type"], inverse["quote"], inverse["settle"]) == ("perpetual", "USD", "BTC")
    assert inverse["expires"] is None and inverse["contract_size_unit"] == "USD"
    linear = one(found, "future", "BTC_USDC-PERPETUAL")
    assert (linear["quote"], linear["contract_size_unit"]) == ("USDC", "BTC")
    dated = first(found, pl.col("type") == "future")
    assert dated["expires"].year >= 2026
    call = first(found, pl.col("option") == "call")
    # The price is in BTC, so the quote is the counter currency.
    assert call["quote"] == "USD" and call["strike"] > 0 and call["expires"]
    spot = first(found, pl.col("type") == "spot")
    assert spot["expires"] is None and spot["contract_size"] is None and spot["settle"] is None
    assert found.filter(pl.col("section").str.contains("combo")).height == 0
