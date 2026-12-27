"""Storage, history and the protection against partial answers, using Bybit's samples."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from forge.instruments import instruments, store
from forge.instruments.refresh import refresh
from forge.instruments.values import coin, exact, parse
from forge.shared.ownership import acquire_file_lock

from .exchange_answers import NOW, Change, edited, run, sample

DAY = 86_400 * 1_000_000_000


def one(root: Path, section: str, symbol: str, **more: Any) -> dict[str, Any]:
    found = instruments(data_root=root, section=section, **more).filter(pl.col("symbol") == symbol)
    assert found.height == 1
    return found.to_dicts()[0]


def history(root: Path, section: str, symbol: str) -> list[dict[str, Any]]:
    found = instruments(data_root=root, section=section, history=True)
    return found.filter(pl.col("symbol") == symbol).sort("valid_from").to_dicts()


def only(sample_name: str, answer: str) -> Change:
    def change(name: str) -> str | None:
        return answer if name == sample_name else None

    return change


def linear(change: Any) -> Change:
    """Change the linear answer's list, and leave the rest."""

    def edit(value: Any) -> None:
        change(value["result"]["list"])

    return only("bybit_linear", edited("bybit_linear", edit))


@pytest.mark.asyncio
async def test_bybit_names_types_coins_steps_dates_and_status(tmp_path: Path) -> None:
    result = (await run(tmp_path, "bybit"))["bybit"]
    assert result.ok

    perpetual = one(tmp_path, "linear", "BTCUSDT")
    assert (perpetual["type"], perpetual["status"]) == ("perpetual", "trading")
    assert (perpetual["base"], perpetual["quote"], perpetual["settle"]) == ("BTC", "USDT", "USDT")
    assert perpetual["price_step"] == Decimal("0.1")
    assert perpetual["expires"] is None and perpetual["funding_hours"] == 8
    assert perpetual["max_leverage"] > 1 and perpetual["listed"].year == 2020

    thousand = one(tmp_path, "linear", "1000PEPEUSDT")
    assert (thousand["base"], thousand["coin"], thousand["coin_multiplier"]) == (
        "1000PEPE",
        "PEPE",
        1000,
    )
    # The same symbol in another section stays its own instrument.
    spot = one(tmp_path, "spot", "BTCUSDT")
    assert spot["type"] == "spot" and spot["settle"] is None and spot["max_leverage"] is None

    futures = instruments(data_root=tmp_path, type="future")
    assert futures.height == 2 and futures["expires"].null_count() == 0
    option = instruments(data_root=tmp_path, type="option").to_dicts()
    assert {row["option"] for row in option} == {"call", "put"}
    assert all(row["strike"] > 0 and row["expires"] for row in option)
    upcoming = instruments(data_root=tmp_path, section="linear").filter(
        pl.col("status") == "upcoming"
    )
    assert upcoming.height == 1


@pytest.mark.asyncio
async def test_no_change_gives_no_new_row_and_a_change_gives_exactly_one(tmp_path: Path) -> None:
    await run(tmp_path, "bybit")
    rows = instruments(data_root=tmp_path, history=True).height

    # The same meaning written differently, in another order.
    def rewrite(listed: list[dict[str, Any]]) -> None:
        for record in listed:
            price = record["priceFilter"]
            price["tickSize"] = price["tickSize"] + ("0" if "." in price["tickSize"] else ".0")
        listed[0] = dict(reversed(list(listed[0].items())))

    await run(tmp_path, "bybit", change=linear(rewrite), now=NOW + DAY)
    assert instruments(data_root=tmp_path, history=True).height == rows
    seen = one(tmp_path, "linear", "BTCUSDT")
    assert seen["last_seen"] > seen["valid_from"]

    def leverage(listed: list[dict[str, Any]]) -> None:
        listed[0]["leverageFilter"]["maxLeverage"] = "75.00"
        listed[0]["somethingNew"] = {"added": "later"}

    await run(tmp_path, "bybit", change=linear(leverage), now=NOW + 2 * DAY)
    assert instruments(data_root=tmp_path, history=True).height == rows + 1
    old, new = history(tmp_path, "linear", "BTCUSDT")
    assert old["valid_to"] == new["valid_from"] and new["max_leverage"] == 75
    assert old["max_leverage"] != 75 and new["first_seen"] == old["first_seen"]
    assert '"somethingNew":{"added":"later"}' in new["everything"]


@pytest.mark.asyncio
async def test_missing_perpetual_is_delisted_and_passed_option_expired(tmp_path: Path) -> None:
    await run(tmp_path, "bybit")
    option = instruments(data_root=tmp_path, type="option").to_dicts()[0]
    later = int(option["expires"].timestamp()) * 1_000_000_000 + DAY

    def gone(name: str) -> str | None:
        if name == "bybit_linear":
            return edited(name, lambda v: v["result"]["list"].pop(0))  # type: ignore[index]
        if name == "bybit_option":
            return edited(name, lambda v: v["result"]["list"].pop(0))  # type: ignore[index]
        return None

    await run(tmp_path, "bybit", change=gone, now=later)
    perpetual = one(tmp_path, "linear", "BTCUSDT")
    assert perpetual["status"] == "delisted" and perpetual["delisted"] is None
    assert one(tmp_path, "option", option["symbol"])["status"] == "expired"
    assert len(history(tmp_path, "linear", "BTCUSDT")) == 2
    # Still missing: nothing more happens. Back again: a new row.
    await run(tmp_path, "bybit", change=gone, now=later + DAY)
    assert len(history(tmp_path, "linear", "BTCUSDT")) == 2
    await run(tmp_path, "bybit", now=later + 2 * DAY)
    assert [row["status"] for row in history(tmp_path, "linear", "BTCUSDT")] == [
        "trading",
        "delisted",
        "trading",
    ]


@pytest.mark.asyncio
async def test_a_failed_second_page_keeps_the_old_section(tmp_path: Path) -> None:
    await run(tmp_path, "bybit")
    before = instruments(data_root=tmp_path, section="linear", history=True).to_dicts()
    first_page = edited("bybit_linear", lambda v: v["result"].update(nextPageCursor="more"))  # type: ignore[union-attr]
    pages: list[str] = []

    def second_fails(name: str) -> str | int | None:
        if name != "bybit_linear":
            return None
        pages.append(name)
        return first_page if len(pages) == 1 else 500

    result = (await run(tmp_path, "bybit", change=second_fails, now=NOW + DAY))["bybit"]
    failed = [section for section in result.sections if not section.ok]
    assert [section.section for section in failed] == ["linear"]
    assert "HTTP 500" in failed[0].message
    assert instruments(data_root=tmp_path, section="linear", history=True).to_dicts() == before
    # The other sections were saved.
    assert one(tmp_path, "spot", "BTCUSDT")["last_seen"].timestamp() * 1e9 == NOW + DAY
    meta = store.read_meta(store.path_of(tmp_path, "bybit"))
    assert "linear" in meta["failed"]  # type: ignore[operator]


def many(count: int) -> str:
    def edit(value: Any) -> None:
        first = value["result"]["list"][0]
        value["result"]["list"] = [first | {"symbol": f"C{n}USDT"} for n in range(count)]

    return edited("bybit_linear", edit)


@pytest.mark.asyncio
@pytest.mark.parametrize(("remaining", "words"), [(0, "empty"), (60, "suddenly missing")])
async def test_empty_answers_and_big_drops_are_suspicious(
    tmp_path: Path, remaining: int, words: str
) -> None:
    full, short = many(100), many(remaining)

    def answers(linear: str) -> Change:
        nothing = '{"retCode":0,"result":{"category":"","list":[],"nextPageCursor":""}}'
        saved = {"bybit_linear": linear, "bybit_prelaunch": nothing}

        def change(name: str) -> str | None:
            return saved.get(name)

        return change

    await run(tmp_path, "bybit", change=answers(full))
    result = (await run(tmp_path, "bybit", change=answers(short)))["bybit"]
    section = next(s for s in result.sections if s.section == "linear")
    assert not section.ok and words in section.message
    kept = instruments(data_root=tmp_path, section="linear")
    assert (
        kept.filter(pl.col("symbol").str.starts_with("C"), pl.col("status") == "trading").height
        == 100
    )


@pytest.mark.asyncio
async def test_one_bad_record_is_skipped_and_not_taken_as_delisted(tmp_path: Path) -> None:
    await run(tmp_path, "bybit")

    def broken(listed: list[dict[str, Any]]) -> None:
        listed[0]["baseCoin"] = None

    result = (await run(tmp_path, "bybit", change=linear(broken), now=NOW + DAY))["bybit"]
    section = next(s for s in result.sections if s.section == "linear")
    assert section.ok and section.skipped == 1
    assert one(tmp_path, "linear", "BTCUSDT")["status"] == "trading"


@pytest.mark.asyncio
async def test_numbers_stay_exact(tmp_path: Path) -> None:
    text = sample("bybit_linear").replace(
        '"symbolId":',
        '"tiny":0.000000000000000000123456789,"huge":123456789012345678901234567890.5,"symbolId":',
        1,
    )
    await run(tmp_path, "bybit", change=only("bybit_linear", text))
    everything = one(tmp_path, "linear", "BTCUSDT")["everything"]
    assert '"tiny":0.000000000000000000123456789' in everything
    assert '"huge":123456789012345678901234567890.5' in everything
    assert parse(everything)
    # A column holds a value only when it fits without rounding.
    assert exact("0.000000000000000001") == Decimal("1e-18")
    assert exact("0.0000000000000000001") is None and exact("1e20") is None
    assert exact("99999999999999999999.5") == Decimal("99999999999999999999.5")


def test_coin_names() -> None:
    assert coin("1000PEPE") == ("PEPE", 1000)
    assert coin("1MBABYDOGE") == ("BABYDOGE", 1_000_000)
    assert coin("1INCH") == ("1INCH", 1)
    assert coin("XBT") == ("BTC", 1)
    assert coin("kPEPE") == ("kPEPE", 1)
    assert coin("kPEPE", thousands=True) == ("PEPE", 1000)


@pytest.mark.asyncio
async def test_only_one_refresh_of_an_exchange_at_a_time(tmp_path: Path) -> None:
    lock = acquire_file_lock(store.folder(tmp_path) / ".bybit.lock")
    try:
        result = (await run(tmp_path, "bybit"))["bybit"]
    finally:
        lock.close()
    assert "already being refreshed" in result.message
    assert not store.path_of(tmp_path, "bybit").exists()


@pytest.mark.asyncio
async def test_an_exchange_that_refuses_says_so(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    [result] = await refresh(tmp_path, ["bybit"], transport=httpx.MockTransport(refuse))
    assert all("refused this computer or country" in s.message for s in result.sections)
    assert not store.path_of(tmp_path, "bybit").exists()
