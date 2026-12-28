"""What is said about each source's files agrees with the code that reads them."""

import re

import pytest

from forge.getdata import catalogue, inside, notebook
from forge.getdata.inside import Asked
from forge.getdata.more import notebooks as more
from forge.getdata.targets import DataTarget

GB = 10**9
TYPES = ("spot", "perpetual", "future", "option", "stock")


def offered() -> list[Asked]:
    """Everything that Get data and the pages of sources offer."""
    return [
        Asked(source.id, kind.id, type, "", "1m", "", "")
        for kind in catalogue.load().kinds
        for source in kind.sources
        # Kalshi's bars and trades are one entry there, and are described as two.
        if not source.adapter and kind.id != "kalshi"
        for type in TYPES
        if getattr(source, type)
    ] + [Asked("kalshi", kind, "option", "", "", "", "") for kind in ("bars", "trades")]


def test_every_source_and_kind_is_described_once() -> None:
    assert offered()
    for one in offered():
        for category in ("", "linear", "inverse") if one.type != "spot" else ("",):
            asked = one._replace(category=category)
            matching = [f for f in inside._read()[1] if _fits(f, asked)]  # pyright: ignore[reportPrivateUsage]
            assert len(matching) == 1, asked
            assert inside.describe(asked) and inside.amounts(asked), asked


def _fits(file: inside._File, one: Asked) -> bool:  # pyright: ignore[reportPrivateUsage]
    return (
        file.source == one.source
        and one.kind in file.kinds
        and (not file.types or one.type in file.types)
        and (not file.only or one.category in file.only)
        and one.category not in file.excluded
    )


def test_the_words_are_whole() -> None:
    _, files, columns = inside._read()  # pyright: ignore[reportPrivateUsage]
    assert {file.columns for file in files} == set(columns)
    for file in files:
        assert len(columns[file.columns]) > 1 or file.columns == "hyperliquid"
    for one in offered():
        about = inside.describe(one)
        assert about
        said = about.model_dump_json()
        assert not re.search(r"\{(base|quote|size|other|price|settle)", said), one
        assert "—" not in said and "!" not in said
        assert about.checked == "none" or any(c.main for c in about.columns), one
        assert all(c.means for c in about.columns if c.main and c.name != "is_maker_ask"), one


NAMED = [
    ("binance", "spot", "", "bars-1m"),
    ("binance", "perpetual", "linear", "bars-1m"),
    ("binance", "perpetual", "inverse", "bars-1m"),
    ("binance", "perpetual", "linear", "mark-1m"),
    ("binance", "spot", "", "trades"),
    ("binance", "perpetual", "linear", "trades"),
    ("binance", "perpetual", "inverse", "trades"),
    ("binance", "perpetual", "linear", "funding"),
    ("binance", "perpetual", "linear", "open-interest"),
    ("binance", "perpetual", "linear", "quotes"),
    ("okx", "spot", "", "bars-1m"),
    ("okx", "perpetual", "linear", "trades"),
    ("okx", "option", "", "option-trades"),
    ("okx", "perpetual", "linear", "funding"),
    ("bybit", "spot", "", "trades"),
    ("bybit", "perpetual", "linear", "trades"),
    ("bybit", "perpetual", "inverse", "trades"),
    ("bitget", "spot", "", "trades"),
    ("gateio", "spot", "", "trades"),
    ("gateio", "perpetual", "linear", "trades"),
    ("gateio", "spot", "", "order-book"),
    ("gateio", "perpetual", "linear", "order-book"),
]


@pytest.mark.parametrize(("source", "type", "category", "data"), NAMED)
def test_the_columns_are_those_the_notebook_reads(
    source: str, type: str, category: str, data: str
) -> None:
    target = DataTarget.model_validate(
        {"source": source, "type": type, "category": category or type, "symbol": "ABCUSDT"}
        | {"base": "ABC", "quote": "USDT"}
    )
    known = inside.meanings(inside.asked(target, data))
    assert known
    time = notebook.time_column(target, data)
    assert known[time].main and known[time].unit == "UTC"
    # The names for files without a heading row are the described ones, in any order.
    assert set(notebook.columns(target, data)) <= set(known)


def test_the_time_column_of_the_other_sources() -> None:
    for kind, time in more._COLUMNS.items():  # pyright: ignore[reportPrivateUsage]
        known = inside.meanings(Asked("cryptohftdata", kind, "spot", "", "", "", ""))
        assert known[time[0]].unit == "UTC", kind


def test_known_rows_and_the_rest_as_a_range() -> None:
    bars = Asked("binance", "bars", "perpetual", "linear", "1m", "ABC", "USDT")
    found = inside.amounts(bars, 30, 1_900_000, has=16 * GB)
    assert found and found.rows and found.opened
    assert (found.rows.low, found.rows.high) == (43_200, 43_200)
    assert 0 < found.opened.low < found.opened.high < 10_000_000
    assert found.memory == "Small. It opens in a second or two."
    trades = inside.amounts(bars._replace(kind="trades", step=""), 30, 3 * GB, has=16 * GB)
    assert trades and trades.rows and trades.rows.low < trades.rows.high
    assert trades.memory.startswith("Bigger than your memory of 16 GB, so the notebook opens one")
    assert not trades.warn
    huge = inside.amounts(bars._replace(kind="trades", step=""), 1, 2 * GB, has=4 * GB)
    assert huge and huge.warn and "may not open it" in huge.memory


def test_nothing_is_invented_before_the_size_is_known() -> None:
    for one in offered():
        found = inside.amounts(one)
        assert found and (found.files, found.opened, found.rows) == (None, None, None)
        assert "GB" not in found.memory
    # CryptoHFTData does not say how large its files are, so nobody knows what is in them.
    found = inside.amounts(Asked("cryptohftdata", "trades", "spot", "", "", "", ""), 24, 10**8)
    assert found and found.files == 24 and found.rows is None and found.opened is None


def test_several_instruments_need_more_memory_at_once() -> None:
    trades = Asked("binance", "trades", "spot", "", "", "", "")
    one = inside.amounts(trades, 300, 30 * GB, has=8 * GB)
    many = inside.amounts(trades, 300, 30 * GB, sets=20, has=8 * GB)
    assert one and many and not one.warn and many.warn


def test_units_follow_the_instrument() -> None:
    linear = inside.meanings(Asked("okx", "bars", "perpetual", "linear", "1m", "ABC", "USDT"))
    assert (linear["vol"].unit, linear["vol_ccy"].unit, linear["close"].unit) == (
        "contracts",
        "ABC",
        "USDT",
    )
    spot = inside.meanings(Asked("okx", "bars", "spot", "", "1m", "ABC", "USDT"))
    assert (spot["vol"].unit, spot["vol_ccy"].unit) == ("ABC", "USDT")
    # Futures files name two columns differently from our list.
    names = inside.meanings(Asked("binance", "trades", "perpetual", "linear", "", "ABC", "USDT"))
    assert names["id"] is names["trade_id"]


def test_only_bars_with_every_minute_can_have_missing_ones() -> None:
    def step(source: str, kind: str = "bars") -> int | None:
        return inside.step(Asked(source, kind, "spot", "", "1m", "", ""))

    assert step("binance") == step("okx") == 60
    assert step("alpaca") is step("massive") is step("binance", "trades") is None
