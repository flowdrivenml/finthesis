"""Backend canonical instrument identity & stream metadata tests."""

from __future__ import annotations

from forge.studio.datasets import Stream, _group_instruments


def test_group_instruments_preserves_canonical_identity() -> None:
    members = [
        {
            "instrument_id": "binance:spot:BTCUSDT",
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "market_category": "spot",
            "instrument_type": "spot",
            "kind": "trades",
        },
        {
            "instrument_id": "binance:linear:BTCUSDT",
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "market_category": "linear",
            "instrument_type": "perpetual",
            "kind": "trades",
        },
        {
            "instrument_id": "binance:linear:BTCUSDT",
            "symbol": "BTCUSDT",
            "exchange": "binance",
            "market_category": "linear",
            "instrument_type": "perpetual",
            "kind": "depth",
        },
        {
            "instrument_id": "bybit:linear:BTCUSDT",
            "symbol": "BTCUSDT",
            "exchange": "bybit",
            "market_category": "linear",
            "instrument_type": "perpetual",
            "kind": "trades",
        },
        {
            "instrument_id": "binance:inverse:BTCUSD_PERP",
            "symbol": "BTCUSD_PERP",
            "exchange": "binance",
            "market_category": "inverse",
            "instrument_type": "perpetual",
            "kind": "depth",
        },
        {
            "instrument_id": "bybit:linear:BTCUSDT:2026-03-27",
            "symbol": "BTCUSDT",
            "exchange": "bybit",
            "market_category": "linear",
            "instrument_type": "future",
            "kind": "trades",
        },
        {
            "instrument_id": "bybit:linear:BTCUSDT:2026-06-26",
            "symbol": "BTCUSDT",
            "exchange": "bybit",
            "market_category": "linear",
            "instrument_type": "future",
            "kind": "trades",
        },
        {
            "instrument_id": "missing:meta",
            "symbol": "FOO",
            "exchange": None,
            "market_category": None,
            "instrument_type": None,
            "kind": None,
        },
    ]
    grouped = _group_instruments(members)
    assert len(grouped) == 7
    by_id = {g.instrument_id: g for g in grouped}
    assert by_id["binance:spot:BTCUSDT"].data_types == ["trades"]
    assert by_id["binance:linear:BTCUSDT"].data_types == ["depth", "trades"]
    assert by_id["bybit:linear:BTCUSDT"].exchange == "bybit"
    assert by_id["binance:inverse:BTCUSD_PERP"].market_category == "inverse"
    assert by_id["missing:meta"].market_category is None
    assert by_id["missing:meta"].data_types == []


def test_stream_event_count_defaults_to_none_not_zero() -> None:
    s = Stream(
        key="a" * 64,
        stream_id="s1",
        kind="trades",
        exchange="binance",
        symbol="BTCUSDT",
        instrument_type="perpetual",
        market_category="linear",
        instrument_id="binance:linear:BTCUSDT",
        start="1767225600000000001",
        finish="1767225600000000001",
        files=["f1"],
        fingerprint="fp",
    )
    assert s.event_count is None
