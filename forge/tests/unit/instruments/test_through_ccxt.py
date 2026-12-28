"""More exchanges through CCXT, from recorded answers."""

import asyncio
from decimal import Decimal
from pathlib import Path

import polars as pl
import pytest

from forge.instruments import query, store, through_ccxt
from forge.instruments.browse import Saved
from forge.instruments.refresh import ExchangeResult, names, refresh
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from .fake_ccxt import VERSION, FakeCcxt, market, saved_root

HOUR = 3_600 * 10**9
START = 1_800_000_000 * 10**9


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    return ProjectPaths(tmp_path.resolve(), tmp_path.resolve() / "data")


@pytest.fixture
def fake(paths: ProjectPaths) -> FakeCcxt:
    return FakeCcxt(paths)


def get(
    paths: ProjectPaths, *exchanges: str, at: int = START, limit: float = 60
) -> dict[str, ExchangeResult]:
    results = asyncio.run(
        refresh(paths.data_root, exchanges, paths=paths, clock=lambda: at, ccxt_timeout=limit)
    )
    return {result.exchange: result for result in results}


def rows(paths: ProjectPaths, exchange: str = "kraken", *, history: bool = False) -> pl.DataFrame:
    return query.table(paths.data_root, exchange, history=history).sort("symbol", "valid_from")


def test_columns_and_exact_numbers(paths: ProjectPaths, fake: FakeCcxt) -> None:
    fake.answer(
        "kraken",
        market(
            "XBT/USDT",
            id="XXBTZUSD",
            base="BTC",
            info={"pair": "XXBTZUSD", "tick": "0.000000000000000001"},
        ),
        market("BTC/USD", "swap", id="PI_XBTUSD", linear=False, inverse=True, quote="USD"),
        market("ETH/USDT", "swap", active=False),
        market("SOL/USDT", active=None, created="1600000000000"),
        market("OLD/USDT", "future", expiry="1600000000000"),
        market(
            "BTC/USDT", "option", strike="100000", optionType="call", expiry="1900000000000",
        ),
        name="Kraken",
    )  # fmt: skip
    result = get(paths, "kraken")["kraken"]
    assert result.ok, result
    assert result.types == {"spot": 2, "perpetual": 2, "future": 1, "option": 1}
    found = {row["symbol"]: row for row in rows(paths).to_dicts()}
    first = found["XXBTZUSD"]
    # The exchange's own id, CCXT's name for the coin and the exact step.
    assert (first["base"], first["coin"], first["section"]) == ("BTC", "BTC", "spot")
    assert first["size_step"] == Decimal("0.000000000000000001")
    assert first["source"] == f"ccxt {VERSION}"
    assert '"tick":"0.000000000000000001"' in first["everything"]
    assert first["contract_size"] is None
    swap = found["PI_XBTUSD"]
    assert (swap["section"], swap["type"]) == ("swap-inverse", "perpetual")
    assert (swap["contract_size"], swap["contract_size_unit"]) == (Decimal("0.001"), "USD")
    assert found["ETHUSDT"]["status"] == "paused"
    assert found["SOLUSDT"]["status"] is None
    assert found["OLDUSDT"]["status"] == "expired"
    assert found["BTCUSDT"]["option"] == "call"
    assert store.shown(paths.data_root)["kraken"] == "Kraken"
    assert (saved_root(paths) / "kraken.parquet").is_file()


@pytest.mark.parametrize(
    ("mode", "price", "expected"),
    [(4, "0.5", Decimal("0.5")), (2, "2", Decimal("0.01")), (3, "5", None)],
)
def test_precision_modes(
    paths: ProjectPaths, fake: FakeCcxt, mode: int, price: str, expected: Decimal | None
) -> None:
    precision = {"price": price, "amount": price}
    fake.answer("bitfinex", market("BTC/USDT", precision=precision), mode=mode)
    assert get(paths, "bitfinex")["bitfinex"].ok
    row = rows(paths, "bitfinex").row(0, named=True)
    assert (row["price_step"], row["size_step"]) == (expected, expected)


@pytest.mark.parametrize(
    ("info", "maker", "taker"),
    [
        ({"last": "1"}, None, None),
        ({"makerFeeRate": "0.001", "takerFeeRate": "0.5"}, "0.001", None),
        # A percentage, and a schedule by volume.
        ({"fees_maker": [["0", "0.1"]], "takerCommission": "20"}, "0.001", "0.002"),
        # A coefficient is not a fee.
        ({"makerFeeCoefficient": "0.001", "takerFeeMultiplier": "0.002"}, None, None),
    ],
)
def test_fees_only_from_the_record(
    paths: ProjectPaths, fake: FakeCcxt, info: object, maker: str | None, taker: str | None
) -> None:
    fake.answer("kraken", market("BTC/USDT", info=info))
    get(paths, "kraken")
    row = rows(paths).row(0, named=True)
    assert row["maker_fee"] == (Decimal(maker) if maker else None)
    assert row["taker_fee"] == (Decimal(taker) if taker else None)


@pytest.mark.parametrize(
    ("info", "leverage"),
    [
        ({"last": "1"}, None),
        ({"maxLeverage": "50"}, "50"),
        ({"leverage_buy": ["2", "3", "50"]}, "50"),
        ({"leverage_buy": []}, None),
    ],
)
def test_leverage_only_from_the_record(
    paths: ProjectPaths, fake: FakeCcxt, info: object, leverage: str | None
) -> None:
    fake.answer("kraken", market("BTC/USDT", info=info))
    get(paths, "kraken")
    assert rows(paths)["max_leverage"][0] == (Decimal(leverage) if leverage else None)


def test_only_a_common_detail_makes_history(paths: ProjectPaths, fake: FakeCcxt) -> None:
    fake.answer("kraken", market("BTC/USDT", info={"last": "1"}))
    get(paths, "kraken")
    fake.answer("kraken", market("BTC/USDT", info={"last": "2"}))
    result = get(paths, "kraken", at=START + HOUR)["kraken"]
    assert sum(s.changed for s in result.sections) == 0
    assert rows(paths, history=True)["everything"].to_list() == ['{"last":"2"}']
    fake.answer("kraken", market("BTC/USDT", active=False, info={"last": "3"}))
    get(paths, "kraken", at=START + 2 * HOUR)
    assert rows(paths, history=True)["status"].to_list() == ["trading", "paused"]
    changes = Saved(paths.data_root).snapshot().changes("kraken", "spot", "BTCUSDT")
    assert [(label, before, after) for _, label, before, after in changes] == [
        ("Status", "trading", "paused")
    ]


def test_a_value_that_follows_the_price_makes_no_history(
    paths: ProjectPaths, fake: FakeCcxt
) -> None:
    def minimum(amount: str) -> dict[str, object]:
        return market("BTC/USDT", "swap", limits={"amount": {"min": amount}})

    fake.answer("bingx", minimum("306.75"))
    get(paths, "bingx")
    fake.answer("bingx", minimum("306.8"))
    get(paths, "bingx", at=START + HOUR)
    assert rows(paths, "bingx", history=True)["smallest_order"].to_list() == [Decimal("306.8")]


def test_an_incomplete_list_does_not_delist_at_once(paths: ProjectPaths, fake: FakeCcxt) -> None:
    everyone = [market(f"C{number}/USDT") for number in range(5)]
    fake.answer("kraken", *everyone)
    get(paths, "kraken")

    def status() -> str:
        return rows(paths).filter(pl.col("symbol") == "C4USDT")["status"][0]

    fake.answer("kraken", *everyone[:4])
    get(paths, "kraken", at=START + HOUR)
    get(paths, "kraken", at=START + HOUR + HOUR // 2)
    assert status() == "trading"
    get(paths, "kraken", at=START + 2 * HOUR)
    assert status() == "delisted"
    # It comes back, goes again and has to be missed twice once more.
    fake.answer("kraken", *everyone)
    get(paths, "kraken", at=START + 3 * HOUR)
    assert status() == "trading"
    fake.answer("kraken", *everyone[:4])
    get(paths, "kraken", at=START + 4 * HOUR)
    assert status() == "trading"


def test_a_big_drop_or_a_missing_section_keeps_the_list(
    paths: ProjectPaths, fake: FakeCcxt
) -> None:
    spot = [market(f"C{number}/USDT") for number in range(60)]
    fake.answer("kraken", *spot, market("BTC/USDT", "swap"))
    get(paths, "kraken")
    for later in (1, 3):
        fake.answer("kraken", *spot[:30])
        result = get(paths, "kraken", at=START + later * HOUR)["kraken"]
        assert [s.ok for s in result.sections] == [False, False]
    assert set(rows(paths)["status"]) == {"trading"}
    assert rows(paths).height == 61


def test_crash_timeout_and_login_stop_only_their_exchange(
    paths: ProjectPaths, fake: FakeCcxt
) -> None:
    fake.answer("kraken", market("BTC/USDT"))
    fake.answer("aster", crash=3)
    fake.answer("kucoin", sleep=60)
    fake.answer("coinbase", **{"raise": "AuthenticationError", "message": "needs apiKey"})
    fake.answer("zonda", **{"raise": "ExchangeNotAvailable", "message": "GET x 451 restricted"})
    found = get(paths, "kraken", "aster", "kucoin", "coinbase", "zonda", limit=2)
    assert found["kraken"].ok
    assert "stopped unexpectedly (code 3)" in found["aster"].message
    assert "within 2 seconds" in found["kucoin"].message
    assert "needs a login" in found["coinbase"].message
    assert "refused this computer or country" in found["zonda"].message
    assert not (saved_root(paths) / "aster.parquet").exists()
    assert rows(paths, "aster").height == 0


def test_without_ccxt(paths: ProjectPaths) -> None:
    assert through_ccxt.installation(paths) is None
    with pytest.raises(FinThesisError, match="need CCXT"):
        names(["kraken"], paths.data_root, paths)
    store.choose(paths.data_root, add=["kraken"])
    result = get(paths, "kraken")["kraken"]
    assert result.message == "CCXT is not installed."


def test_our_own_and_other_markets_are_not_offered(paths: ProjectPaths, fake: FakeCcxt) -> None:
    offered = through_ccxt.listing(paths, fake.id)
    # Popular ones first.
    popular = ["kraken", "krakenfutures", "coinbase", "kucoin", "bingx", "bitfinex", "aster"]
    assert offered == [*popular, "zonda"]
    with pytest.raises(FinThesisError, match="does not offer binanceus"):
        names(["binanceus"], paths.data_root, paths)


def test_the_chosen_environment(paths: ProjectPaths, fake: FakeCcxt) -> None:
    other = FakeCcxt(paths, "zzz")
    assert through_ccxt.installation(paths) == through_ccxt.Installation(
        fake.id, "research", VERSION
    )
    chosen = through_ccxt.installation(paths, other.id)
    assert chosen is not None
    assert chosen.name == "zzz"


def test_removing_and_adding_again(paths: ProjectPaths, fake: FakeCcxt) -> None:
    fake.answer("kraken", market("BTC/USDT"))
    get(paths, "kraken")
    file = saved_root(paths) / "kraken.parquet"
    before = file.read_bytes()
    store.choose(paths.data_root, remove=["kraken"])
    assert "kraken" not in store.shown(paths.data_root)
    assert query.table(paths.data_root).height == 0
    assert Saved(paths.data_root).snapshot().rows.height == 0
    assert "kraken" not in names([], paths.data_root, paths)
    assert file.read_bytes() == before
    store.choose(paths.data_root, add=["kraken"])
    assert query.table(paths.data_root)["symbol"].to_list() == ["BTCUSDT"]
    assert "kraken" in names([], paths.data_root, paths)


def test_a_file_written_before_the_source_column(paths: ProjectPaths, fake: FakeCcxt) -> None:
    fake.answer("kraken", market("BTC/USDT"))
    get(paths, "kraken")
    old = paths.data_root / "instruments" / "bybit.parquet"
    pl.read_parquet(saved_root(paths) / "kraken.parquet").drop("source").with_columns(
        exchange=pl.lit("bybit")
    ).write_parquet(old)
    table = query.table(paths.data_root)
    assert dict(table.select("exchange", "source").iter_rows()) == {
        "bybit": "exchange",
        "kraken": f"ccxt {VERSION}",
    }
    assert [row["source"] for row in store.read_rows(old)] == ["exchange"]
