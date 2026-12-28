"""The plain words: the file itself, and how each exchange's values are shown."""

import asyncio
from pathlib import Path

import pytest

from forge.instruments import details, markets, query
from forge.instruments.browse import differences, leaves

from .exchange_answers import run


def test_the_file_is_valid() -> None:
    catalogue = details.load()
    assert len(set(catalogue.topics)) == len(catalogue.topics)
    for detail in catalogue.details.values():
        assert detail.topic in catalogue.topics and detail.topic != details.TECHNICAL, detail.id
        assert len(detail.name.split()) <= 4, detail.name
        assert len(detail.about.split()) <= 15, detail.about
        assert detail.show in details.NUMBERS | {"text", "date", "yes/no", "list"}, detail.id
        assert detail.checked or detail.column, detail.id
        assert all(link.startswith("https://") for link in detail.checked), detail.id
    for ids in catalogue.sets.values():
        assert set(ids) <= set(catalogue.details)
    columns = [d.column for d in catalogue.details.values() if d.column]
    assert len(set(columns)) == len(columns)


def test_no_raw_field_is_used_twice() -> None:
    for key, found in details.load().by_field.items():
        for index, (name, detail) in enumerate(found):
            for other, second in found[index + 1 :]:
                overlap = not name.sections or not other.sections
                overlap = overlap or bool(set(name.sections) & set(other.sections))
                assert not overlap, (key, detail.id, second.id)


def test_two_details_with_one_id_are_refused(tmp_path: Path) -> None:
    one = '[[detail]]\nid="a"\nname="A"\nabout="x"\ntopic="Basics"\nshow="text"\n'
    file = tmp_path / "details.toml"
    file.write_text('topics=["Basics"]\n[sets]\n' + one + one)
    with pytest.raises(ValueError, match="Two details"):
        details.load(file)


def test_recorded_fields_are_explained_or_keep_their_own_name(tmp_path: Path) -> None:
    exchanges = ("binance", "bybit", "okx", "bitget", "gateio")
    asyncio.run(run(tmp_path, *exchanges))
    catalogue = details.catalogue()
    explained = set[tuple[str, str]]()
    for row in query.table(tmp_path).iter_rows(named=True):
        for name, raw in leaves(row["everything"]).items():
            found = catalogue.of(row["exchange"], row["section"], name)
            if found:
                explained.add((str(row["exchange"]), found.id))
                # Reading a value never fails.
                details.raw_value(found, row["exchange"], name, raw)
    for exchange in exchanges:
        assert len({d for e, d in explained if e == exchange}) >= 10, exchange


@pytest.mark.parametrize(
    ("detail", "exchange", "name", "raw", "expected"),
    [
        ("largest_order", "bitget", "maxOrderQty", "0", None),
        ("max_price", "binance", "filters.PRICE_FILTER.maxPrice", "0.00000000", None),
        ("largest_order", "binance", "filters.LOT_SIZE.maxQty", "92141578.00000000", "92141578"),
        ("closing_only_from", "bitget", "limitOpenTime", "-1", None),
        ("delivery_or_delisting", "bybit", "deliveryTime", "0", None),
        ("listed", "bybit", "launchTime", "1700000000000", "2023-11-14T22:13:20+00:00"),
        ("listed", "gateio", "create_time", "1700000000", "2023-11-14T22:13:20+00:00"),
        ("funding_hours", "bybit", "fundingInterval", "480", "8"),
        ("funding_hours", "gateio", "funding_interval", "28800", "8"),
        ("funding_hours", "bitget", "fundInterval", "8", "8"),
        ("maker_fee", "bitget", "makerFeeRate", "0.0002", "0.0002"),
        ("taker_fee", "gateio", "fee", "0.2", "0.002"),
        ("largest_position_share", "okx", "posLmtPct", "30", "0.3"),
        ("trailing_above_max", "binance", "x", "2000", "0.2"),
        ("size_step", "hyperliquid", "szDecimals", "0", "1"),
        ("price_step", "gateio", "precision", "5", "0.00001"),
        ("trailing_stop", "binance", "allowTrailingStop", "true", "yes"),
        ("real_world_asset", "bitget", "isRwa", "NO", "no"),
        ("warning_label", "bybit", "stTag", "1", "yes"),
        ("contract_direction", "deribit", "instrument_type", "reversed", "Inverse"),
        ("underlying_type", "okx", "instCategory", "3", "Stocks"),
        ("option_side", "gateio", "is_call", "false", "put"),
        ("order_types", "binance", "orderTypes", '["LIMIT","MARKET"]', "LIMIT; MARKET"),
        ("smallest_order", "okx", "minSz", "", None),
    ],
)
def test_values_from_each_exchange(
    detail: str, exchange: str, name: str, raw: str, expected: str | None
) -> None:
    found = details.catalogue().details[detail]
    assert details.raw_value(found, exchange, name, raw) == expected


def row(exchange: str, section: str, **changes: object) -> dict[str, object]:
    found = {"exchange": exchange, "section": section, "type": "perpetual", "base": "BTC"}
    return found | {"quote": "USDT", "settle": "USDT", "contract_size_unit": None} | changes


@pytest.mark.parametrize(
    ("detail", "name", "instrument", "expected"),
    [
        ("largest_order", None, row("binance", "usdm"), "BTC"),
        ("largest_order", None, row("binance", "coinm"), "contracts"),
        ("largest_order", None, row("binance", "option"), None),
        ("largest_order", None, row("bybit", "inverse"), None),
        ("largest_order", None, row("okx", "SPOT", type="spot"), "BTC"),
        ("largest_order", None, row("okx", "SWAP"), "contracts"),
        ("largest_market_order", "maxMktSz", row("okx", "SPOT", type="spot"), "USDT"),
        ("largest_market_order", "maxMktSz", row("okx", "SWAP"), "contracts"),
        ("smallest_order", None, row("bitget", "SPOT", type="spot"), "BTC"),
        ("largest_order", None, row("bitget", "SPOT", type="spot"), None),
        ("largest_order", None, row("bitget", "COIN-FUTURES", quote="USD"), None),
        ("largest_order", None, row("gateio", "futures_usdt"), "contracts"),
        ("largest_order", None, row("deribit", "future", settle="BTC", quote="USD"), "USD"),
        ("largest_order", None, row("deribit", "future", settle="USDC"), "BTC"),
        ("largest_order", None, row("kraken", "swap-linear"), "contracts"),
        ("smallest_order_value", None, row("bybit", "linear"), "USDT"),
        ("largest_position_usd", None, row("okx", "SWAP"), "USD"),
        ("price_step", None, row("binance", "usdm"), None),
    ],
)
def test_units(
    detail: str, name: str | None, instrument: dict[str, object], expected: str | None
) -> None:
    assert details.unit(details.catalogue().details[detail], instrument, name) == expected


def test_a_change_is_told_in_the_same_words(tmp_path: Path) -> None:
    asyncio.run(run(tmp_path, "bybit"))
    found = query.table(tmp_path).filter(symbol="BTCUSDT", section="linear")
    old: dict[str, object] = dict(found.row(0, named=True))
    everything = str(old["everything"]).replace('"maxMktOrderQty":"', '"maxMktOrderQty":"9')
    assert everything != old["everything"]
    new: dict[str, object] = old | {"everything": everything}
    (change,) = differences(old, new)
    assert change.label == "Largest market order"
    before = change.read(old, change.before)
    after = change.read(new, change.after)
    assert before and after and before.endswith(" BTC") and after.endswith(" BTC")
    assert before != after


def test_every_list_detail_has_plain_words() -> None:
    lists = details.load().lists
    assert set(lists) == {(market, key) for market, keys in markets.COLUMNS.items() for key in keys}
    for name, about in lists.values():
        assert len(name.split()) <= 4 and len(about.split()) <= 15, name
