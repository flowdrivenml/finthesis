"""Markets other than crypto, and old files that do not say which they are."""

import asyncio
import io
import time
from pathlib import Path

import polars as pl
import pytest

from forge.instruments import finance_database as fd
from forge.instruments import markets, query, store
from forge.instruments.follows import follows

from .exchange_answers import NOW, run
from .list_samples import SEVEN, parquet, serve, stock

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


def get(root: Path, files: dict[str, bytes], now: int = NOW) -> list[fd.ListResult]:
    transport, asked = serve(files)
    results = asyncio.run(fd.fetch(root, list(files), transport=transport, clock=lambda: now))
    # Only the project's own repository is ever asked.
    assert all(a.startswith("https://raw.githubusercontent.com/JerBouma/") for a in asked)
    return results


def stocks(root: Path, rows: list[dict[str, object]] = SEVEN) -> markets.Snapshot:
    (result,) = get(root, {"stocks": parquet(rows)})
    assert result.ok, result.message
    return markets.Saved(root).snapshot("stocks")


def symbols(snapshot: markets.Snapshot, **chosen: object) -> list[str]:
    wanted = markets.Wanted("stocks", **chosen)  # type: ignore[arg-type]
    return sorted(snapshot.select(wanted)["symbol"])


def test_each_company_shows_its_main_listing(tmp_path: Path) -> None:
    found = stocks(tmp_path)
    assert symbols(found) == [
        "7203.T", "AAPL", "ASML", "ASML.AS", "HSBA.L", "MSFT", "SAP", "SAP.DE", "SIE.DE",
    ]  # fmt: skip
    assert found.listings_of("SIE.HM")["symbol"].to_list()[:2] == ["SIE.DE", "SIE.F"]
    row = found.select(markets.Wanted("stocks", search="APC.DE")).row(0, named=True)
    # A search shows the listing that matched, and how many the company has.
    assert (row["symbol"], row["listings"]) == ("APC.DE", 3)


def test_country_is_the_company_and_listed_in_is_the_exchange(tmp_path: Path) -> None:
    found = stocks(tmp_path)
    assert symbols(found, any_of={"country": ("Netherlands",)}) == ["ASML", "ASML.AS"]
    # Choosing where it is listed shows that listing instead of the main one.
    listed = {"listed_in_country": ("United Kingdom",)}
    assert symbols(found, any_of=listed) == ["HSBA.L", "TYT.L"]
    both = {"country": ("Japan", "Germany"), "listed_in_country": ("Germany",)}
    assert symbols(found, any_of=both) == ["SAP.DE", "SIE.DE", "TOM.F"]
    counts = dict(found.facet(markets.Wanted("stocks", any_of=both), "country"))
    # Each choice is counted with the others, so a second country can be ticked.
    assert counts["United States"] == 2 and counts["Japan"] == 1


def test_grouping_never_uses_the_name(tmp_path: Path) -> None:
    rows = [
        stock("A1", "XNAS", "United States", name="Same Name"),
        stock("A2", "XFRA", "United States", name="Same Name"),
        stock("B1", "XNAS", None, isin="XX1"),
        stock("B2", "XFRA", None, isin="XX1"),
    ]
    found = stocks(tmp_path, rows)
    assert symbols(found) == ["A1", "A2", "B1"]
    assert symbols(found, any_of={"country": (markets.NOT_KNOWN,)}) == ["B1"]


def test_long_texts_are_left_out_and_size_is_only_rough(tmp_path: Path) -> None:
    found = stocks(tmp_path)
    saved = pl.read_parquet(fd.path_of(tmp_path, "stocks"))
    assert not any("A long text" in e for e in saved["everything"])
    row = found.select(markets.Wanted("stocks", search="AAPL")).row(0, named=True)
    assert row["company_size"] == "Mega Cap"
    assert saved["price_step"].null_count() == saved.height


def test_delisted_is_not_the_same_as_gone_from_the_list(tmp_path: Path) -> None:
    stocks(tmp_path, [*SEVEN, stock("OLD", "XNAS", "United States", delisted=True)])
    stocks_after = [row for row in SEVEN if row["symbol"] != "MSF.F"]
    (result,) = get(tmp_path, {"stocks": parquet(stocks_after)}, now=NOW + 10**9)
    assert (result.added, result.changed, result.gone) == (0, 0, 2)
    found = markets.Saved(tmp_path).snapshot("stocks")
    everything = markets.Wanted("stocks", delisted=True)
    status = dict(found.rows.select("symbol", "status").iter_rows())
    # Neither is called delisted only because the list stopped having it.
    assert status["MSF.F"] == status["OLD"] == "removed"
    assert "OLD" in set(found.select(everything)["symbol"])
    history = store.load(fd.path_of(tmp_path, "stocks"))
    assert history.filter(symbol="MSF.F").height == 2

    (again,) = get(tmp_path, {"stocks": parquet(stocks_after)}, now=NOW + 2 * 10**9)
    assert (again.added, again.changed, again.gone) == (0, 0, 0)


def test_delisted_companies_are_hidden_until_asked_for(tmp_path: Path) -> None:
    found = stocks(tmp_path, [*SEVEN, stock("OLD", "XNAS", "United States", delisted=True)])
    assert "OLD" not in symbols(found)
    assert "OLD" in symbols(found, delisted=True)


def test_forex_uses_the_currencies_never_the_symbol(tmp_path: Path) -> None:
    def pair(symbol: str, base: str, quote: str) -> dict[str, object]:
        return {
            "symbol": symbol,
            "name": f"{base}/{quote}",
            "base_currency": base,
            "quote_currency": quote,
        }

    rows = [
        pair("AEDBRX=X", "AED", "BRX"),
        pair("USD=X", "USD", "USD"),
        pair("JPY=X", "USD", "JPY"),
        pair("EURUSD=X", "EUR", "USD"),
    ]
    get(tmp_path, {"forex": parquet(rows)})
    found = markets.Saved(tmp_path).snapshot("forex").select(markets.Wanted("forex"))
    assert found["symbol"].to_list() == ["EURUSD=X", "JPY=X", "AEDBRX=X", "USD=X"]
    assert found.row(1, named=True)["quote"] == "JPY"


@pytest.mark.parametrize("broken", [b"", b"half a fi", parquet(SEVEN)[:200]])
def test_a_failed_or_half_download_keeps_the_old_list(tmp_path: Path, broken: bytes) -> None:
    stocks(tmp_path)
    path = fd.path_of(tmp_path, "stocks")
    before = path.read_bytes()
    (result,) = get(tmp_path, {"stocks": broken}, now=NOW + 1)
    assert not result.ok and result.message
    assert path.read_bytes() == before


def test_a_list_that_suddenly_shrinks_is_not_taken(tmp_path: Path) -> None:
    rows = [stock(f"S{n}", "XNAS", "United States") for n in range(100)]
    stocks(tmp_path, rows)
    (result,) = get(tmp_path, {"stocks": parquet(rows[:40])}, now=NOW + 1)
    assert not result.ok and "suddenly missing" in result.message
    assert markets.Saved(tmp_path).snapshot("stocks").rows.height == 100


def test_quarter_of_a_million_rows_stay_fast(tmp_path: Path) -> None:
    number = pl.int_range(0, 250_000).cast(pl.String)
    big = pl.select(
        symbol="S" + number,
        name="Company " + number,
        currency=pl.lit("USD"),
        mic=pl.lit("XNAS"),
        country=pl.lit("United States"),
        delisted=pl.lit(False),
        isin=pl.lit(None, pl.String),
        shareclass_figi="F" + (pl.int_range(0, 250_000) // 3).cast(pl.String),
    )
    buffer = io.BytesIO()
    big.write_parquet(buffer)
    get(tmp_path, {"stocks": buffer.getvalue()})
    found = markets.Saved(tmp_path).snapshot("stocks")
    started = time.perf_counter()
    wanted = markets.Wanted("stocks", search="company 12", any_of={"currency": ("USD",)})
    assert found.select(wanted).height > 0
    found.facet(wanted, "country")
    assert time.perf_counter() - started < 1


def test_the_indices_people_know_come_first(tmp_path: Path) -> None:
    symbols = ["^AAA", "^FTSE", "^GDAXI", "^NDX", "^GSPC"]
    content = parquet(
        [
            {
                "symbol": symbol,
                "name": f"{number} invented index",
                "currency": "USD",
                "category_group": "Equities",
                "category": "Broad",
                "exchange": "SNP",
                "mic": "XNAS",
            }
            for number, symbol in enumerate(symbols)
        ]
    )
    table, _ = fd.merge(pl.DataFrame(schema=store.SCHEMA), fd.convert("indices", content), 1)
    store.write_table(fd.path_of(tmp_path, "indices"), table, {})
    snapshot = markets.Snapshot(tmp_path, "indices")
    opened = snapshot.select(markets.Wanted("indices"))["symbol"].to_list()
    assert opened == ["^GSPC", "^NDX", "^GDAXI", "^FTSE", "^AAA"]
    # A chosen order is still obeyed.
    by_name = snapshot.select(markets.Wanted("indices", sort="name"))["symbol"].to_list()
    assert by_name == symbols
