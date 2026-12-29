"""The Instruments page's requests: filtering, paging, details and refreshing."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from forge.instruments import alpaca, finance_database, markets, store
from forge.startup.context import ApplicationContext, build_context
from forge.studio import app as studio
from forge.studio import data_sources
from forge.studio import instruments as page
from forge.studio.session import Session
from forge.tests.unit.instruments.exchange_answers import NOW, edited, run, sample
from forge.tests.unit.instruments.fake_ccxt import VERSION, FakeCcxt, market, saved_root
from forge.tests.unit.instruments.list_samples import SEVEN, parquet, serve, stock

DAY = 86_400 * 10**9


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    (tmp_path / "engine").mkdir()
    return build_context(project_root=tmp_path, testing=True)


def client(context: ApplicationContext, refreshes: page.Refreshes) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(page.router(context, refreshes))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def unreachable(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Looking must not contact an exchange: {request.url}")


@pytest.mark.anyio
async def test_filters_columns_options_and_details(context: ApplicationContext) -> None:
    root = context.paths.data_root
    refreshes = page.Refreshes(context, httpx.MockTransport(unreachable))
    async with client(context, refreshes) as api:
        empty = (await api.get("/instruments")).json()
        assert empty["rows"] == [] and all(e["count"] == 0 for e in empty["exchanges"])

        await run(root, "binance", "bybit", "okx", now=NOW - 2 * DAY)
        changed = edited(
            "bybit_linear",
            lambda v: v["result"]["list"][0]["leverageFilter"].update(maxLeverage="77.00"),  # type: ignore[index, union-attr]
        )
        await run(
            root,
            "bybit",
            now=NOW - DAY,
            change=lambda name: changed if name == "bybit_linear" else None,
        )

        # A common detail; instruments without it are counted, not silently dropped.
        query = {"type": "perpetual", "coin": "BTC", "f": "max_leverage~ge~50"}
        found = (await api.get("/instruments", params=query | {"column": "max_leverage"})).json()
        assert {r["exchange"] for r in found["rows"]} == {"bybit", "okx"}
        assert all(float(r["values"]["max_leverage"]) >= 50 for r in found["rows"])
        assert found["left_out"] >= 1

        # An exchange's own nested field, and sorting numbers as numbers.
        own = "bybit:leverageFilter.maxLeverage"
        listed = (await api.get("/instruments/fields")).json()
        assert {
            "key": own,
            "label": "leverageFilter.maxLeverage",
            "exchange": "bybit",
            "kind": "number",
        } in listed
        found = (
            await api.get(
                "/instruments",
                params={"f": f"{own}~ge~9", "column": own, "sort": own, "descending": "true"},
            )
        ).json()
        values = [float(r["values"][own]) for r in found["rows"]]
        assert values == sorted(values, reverse=True) and found["left_out"] > 0
        # Empty values go last, whichever way.
        for descending in ("true", "false"):
            rows = (
                await api.get(
                    "/instruments",
                    params={
                        "sort": "max_leverage",
                        "column": "max_leverage",
                        "descending": descending,
                    },
                )
            ).json()["rows"]
            empties = [r["values"].get("max_leverage") is None for r in rows]
            assert empties == sorted(empties)

        # Options are one row for each exchange and coin, then expiries and strikes.
        groups = (await api.get("/instruments", params={"type": "option"})).json()["rows"]
        assert all(r["options"] and r["symbol"] is None for r in groups)
        expiries = (
            await api.get("/instruments/options", params={"exchange": "bybit", "coin": "BTC"})
        ).json()
        assert expiries[0]["strikes"][0]["call"]["symbol"].startswith("BTC-")

        details = (
            await api.get(
                "/instruments/details",
                params={"exchange": "bybit", "section": "linear", "symbol": "BTCUSDT"},
            )
        ).json()
        assert {"name": "priceFilter.tickSize", "value": "0.10"} in details["everything"]
        # One change is told once, though the column and the field both moved.
        assert [c["label"] for c in details["changes"]] == ["Maximum leverage"]
        assert {a["exchange"] for a in details["also"]} == {"binance", "okx"}
        assert (await api.get("/instruments", params={"f": "max_leverage~ge~x"})).status_code == 422


@pytest.mark.anyio
async def test_refresh_reports_each_exchange_and_can_be_stopped(
    context: ApplicationContext,
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.bitget.com":
            return httpx.Response(
                200,
                content=sample(
                    "bitget_" + request.url.params["category"].lower().replace("-", "_")
                ),
            )
        return httpx.Response(403)

    refreshes = page.Refreshes(context, httpx.MockTransport(answer))
    async with client(context, refreshes) as api:
        started = await api.post("/instruments/refresh", json={"exchanges": ["bitget", "okx"]})
        assert started.status_code == 200
        assert refreshes.thread
        refreshes.thread.join(timeout=60)
        job = (await api.get("/instruments/refresh")).json()
        states = {e["exchange"]: e for e in job["exchanges"]}
        assert not job["running"] and states["bitget"]["state"] == "done"
        assert states["okx"]["state"] == "failed"
        assert states["okx"]["message"].count("refused this computer") == 1
        assert (
            await api.post("/instruments/refresh", json={"exchanges": ["no"]})
        ).status_code == 409

    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        return httpx.Response(200)

    refreshes = page.Refreshes(context, httpx.MockTransport(never))
    async with client(context, refreshes) as api:
        await api.post("/instruments/refresh", json={"exchanges": ["bitget"]})
        again = await api.post("/instruments/refresh", json={"exchanges": ["bitget"]})
        assert again.status_code == 409
        stopped = (await api.post("/instruments/refresh/stop")).json()
        assert not stopped["running"] and stopped["exchanges"][0]["state"] == "stopped"


@pytest.mark.anyio
async def test_the_page_works_without_a_registry(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    def none(_: ApplicationContext) -> None:
        return None

    monkeypatch.setattr(studio, "registry", none)
    session = Session(8123)
    app = studio.create_app(context, session, browser=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=session.origin,
        cookies={session.cookie: session._session},  # pyright: ignore[reportPrivateUsage]
    ) as client:
        assert (await client.get("/api/v1/datasets")).status_code == 409
        for path in ("", "/fields", "/coins", "/refresh"):
            assert (await client.get("/api/v1/instruments" + path)).status_code == 200


@pytest.mark.anyio
async def test_adding_and_removing_exchanges_through_ccxt(context: ApplicationContext) -> None:
    refreshes = page.Refreshes(context, httpx.MockTransport(unreachable))
    async with client(context, refreshes) as api:
        without = (await api.get("/instruments/ccxt")).json()
        assert without == {
            "environment": None,
            "version": None,
            "environments": [],
            "exchanges": [],
        }
        refused = await api.post("/instruments/refresh", json={"exchanges": ["kraken"]})
        assert refused.status_code == 409 and "need CCXT" in refused.json()["detail"]

        fake = FakeCcxt(context.paths)
        fake.answer("kraken", market("BTC/USDT"), name="Kraken")
        fake.answer("zonda", **{"raise": "AuthenticationError"})
        offered = (await api.get("/instruments/ccxt")).json()
        assert offered["version"] == VERSION
        assert offered["environments"] == [{"id": fake.id, "name": "research", "version": VERSION}]
        assert [e["name"] for e in offered["exchanges"][:2]] == ["kraken", "krakenfutures"]
        assert not any(e["added"] for e in offered["exchanges"])

        started = await api.post("/instruments/refresh", json={"exchanges": ["kraken", "zonda"]})
        assert [e["label"] for e in started.json()["exchanges"]] == ["Kraken", "Zonda"]
        assert refreshes.thread
        refreshes.thread.join(timeout=60)
        done = {
            e["exchange"]: e for e in (await api.get("/instruments/refresh")).json()["exchanges"]
        }
        assert done["kraken"]["state"] == "done"
        assert done["zonda"]["state"] == "failed" and "needs a login" in done["zonda"]["message"]

        listed = (await api.get("/instruments")).json()
        assert [(r["exchange"], r["symbol"]) for r in listed["rows"]] == [("kraken", "BTCUSDT")]
        one = {"exchange": "kraken", "section": "spot", "symbol": "BTCUSDT"}
        details = (await api.get("/instruments/details", params=one)).json()
        assert details["through"] == f"ccxt {VERSION}" and details["about"] == "Kraken spot"

        kept = await api.post("/instruments/ccxt/remove", json={"exchange": "kraken"})
        assert {e["name"] for e in kept.json()["exchanges"] if e["added"]} == {"zonda"}
        assert (await api.get("/instruments")).json()["rows"] == []
        assert (saved_root(context.paths) / "kraken.parquet").is_file()
        # Added again, its saved list is there before anything is fetched.
        store.choose(context.paths.data_root, add=["kraken"])
        assert len((await api.get("/instruments")).json()["rows"]) == 1


@pytest.mark.anyio
async def test_plain_words_units_and_old_names(context: ApplicationContext) -> None:
    await run(context.paths.data_root, "binance", "bybit", "okx", "bitget", "gateio")
    async with client(context, page.Refreshes(context)) as api:
        catalogue = (await api.get("/instruments/catalogue")).json()
        words = {w["key"]: w for w in catalogue["fields"]}
        assert words["max_leverage"]["label"] == "Maximum leverage"
        assert words["max_leverage"]["originals"]
        # A field with no explanation keeps its own name.
        unexplained = [w for w in words.values() if w["topic"] == "Technical"]
        assert unexplained and all(w["about"] == "Not explained yet" for w in unexplained)
        assert all(":" in w["key"] for w in unexplained)

        # Amounts in different units are not compared until one is chosen.
        query = {"f": "smallest_order~le~1000000", "column": "smallest_order"}
        found = (await api.get("/instruments", params=query)).json()
        (need,) = found["needs_unit"]
        assert need["key"] == "smallest_order" and {"BTC", "contracts"} <= set(need["units"])
        coins = query | {"f": "smallest_order@BTC~le~1000000"}
        found = (await api.get("/instruments", params=coins)).json()
        assert not found["needs_unit"] and found["left_out"] > 0
        single = [r for r in found["rows"] if not r["options"]]
        assert single and all(r["shown"]["smallest_order"].endswith(" BTC") for r in single)

        listed = await api.get("/instruments", params={"sort": "smallest_order"})
        assert [n["key"] for n in listed.json()["needs_unit"]] == ["smallest_order"]

        # A field the exchange starts sending later is kept, under its own name.
        later = edited(
            "bybit_linear",
            lambda v: v["result"]["list"][0].update(brandNewRule="7"),  # type: ignore[index, union-attr]
        )
        await run(
            context.paths.data_root,
            "bybit",
            now=NOW + DAY,
            change=lambda name: later if name == "bybit_linear" else None,
        )
        catalogue = (await api.get("/instruments/catalogue")).json()
        (new_field,) = [w for w in catalogue["fields"] if w["key"] == "bybit:brandNewRule"]
        assert (new_field["topic"], new_field["example"]) == ("Technical", "7")

        # The old name of a column still works.
        old = (await api.get("/instruments", params={"f": "option~is~call"})).json()
        new = (await api.get("/instruments", params={"f": "option_side~is~call"})).json()
        assert old["total"] == new["total"] > 0

        preview = (await api.get("/instruments/preview", params={"column": "price_step"})).json()
        assert len({r["exchange"] for r in preview}) == 3
        assert (await api.get("/instruments", params={"column": "nothing"})).status_code == 422


@pytest.mark.anyio
async def test_a_product_on_a_crypto_exchange_stays_crypto(context: ApplicationContext) -> None:
    def shares(value: dict[str, object]) -> None:
        value["result"]["list"][0]["symbolType"] = "stock"  # type: ignore[index]

    changed = edited("bybit_linear", shares)
    await run(
        context.paths.data_root,
        "bybit",
        change=lambda name: changed if name == "bybit_linear" else None,
    )
    async with client(context, page.Refreshes(context)) as api:
        rows = (await api.get("/instruments", params={"type": "perpetual"})).json()["rows"]
        (row,) = [r for r in rows if r["follows"]]
        assert row["follows"] == "a stock"
        params = {key: row[key] for key in ("exchange", "section", "symbol")}
        details = (await api.get("/instruments/details", params=params)).json()
        assert details["about"].endswith("Follows a stock")


@pytest.mark.anyio
async def test_market_tabs(context: ApplicationContext, monkeypatch: pytest.MonkeyPatch) -> None:
    root = context.paths.data_root
    await run(root, "bybit")
    transport, asked = serve({"stocks": parquet(SEVEN)})
    plain = finance_database.fetch

    async def fetch(data_root: Path, chosen: list[str], **kwargs: object) -> object:
        return await plain(data_root, chosen, transport=transport)

    monkeypatch.setattr(finance_database, "fetch", fetch)
    async with client(context, page.Refreshes(context)) as api:
        # Opening the page and its tabs asks nobody.
        tabs = (await api.get("/instruments/markets")).json()
        assert [t["market"] for t in tabs] == ["crypto", "stocks", "etfs", "indices", "forex"]
        empty = (await api.get("/instruments/markets/stocks")).json()
        assert not empty["listed"] and empty["rows"] == [] and not asked

        got = (await api.post("/instruments/markets/get", json={"market": "stocks"})).json()
        assert got["ok"] and len(asked) == 1
        params = httpx.QueryParams("country=Japan&country=Germany&search=a")
        found = (await api.get("/instruments/markets/stocks", params=params)).json()
        assert {r["symbol"] for r in found["rows"]} == {"SIE.DE", "SAP", "SAP.DE", "7203.T"}
        (country,) = [f for f in found["facets"] if f["key"] == "country"]
        assert country["label"] == "Country"
        (row,) = [r for r in found["rows"] if r["symbol"] == "SIE.DE"]
        assert row["others"] == 2 and row["shown"]["listed_in_country"] == "XETRA, Germany"

        # A search also says what other tabs have.
        tabs = (await api.get("/instruments/markets", params={"search": "btc"})).json()
        assert tabs[0]["matching"] > 0 and tabs[1]["matching"] == 0
        details = (
            await api.get("/instruments/markets/stocks/details", params={"symbol": "AAPL"})
        ).json()
        assert (details["get"]["call"], details["get"]["symbol"]) == ("equity", "AAPL")
        assert [other["symbol"] for other in details["listings"]] == ["APC.DE", "AAPL.MX"]
        # A notebook that found nothing is remembered, with its day.
        data_sources.no_data_file(root).write_text("2026-12-28 equity AAPL\n")
        again = await api.get("/instruments/markets/stocks/details", params={"symbol": "AAPL"})
        assert "No data was found on 28 Dec." in again.json()["get"]["notes"]
        assert (await api.get("/instruments/markets/crypto")).status_code == 422
        bad = await api.get("/instruments/markets/stocks", params={"f": "leverage~is~1"})
        assert bad.status_code == 422


def test_the_openbb_notebook_cannot_be_given_code(context: ApplicationContext) -> None:
    body = {"project": "0" * 32, "name": "a", "environment": "e", "call": "equity"}
    for symbol in ('A"); import os #', "A\nB", "x" * 40):
        with pytest.raises(ValidationError):
            data_sources.LibraryNotebook.model_validate(body | {"symbol": symbol})
    code = data_sources.openbb_code(context.paths, "currency", "EURUSD")
    compile(code, "notebook", "exec")
    assert "symbol = 'EURUSD'" in code and "obb.yfinance.currency.price.historical" in code


def saved_lists(root: Path) -> None:
    fund = stock("SPY", "ARCX", "United States") | {"category_group": "Equities"}
    for tab, rows in (("stocks", SEVEN), ("etfs", [fund])):
        table = finance_database.convert(tab, parquet(rows))
        path = finance_database.path_of(root, tab)
        path.parent.mkdir(parents=True, exist_ok=True)
        table.write_parquet(path)


def alpaca_has(root: Path, listed: dict[str, str]) -> None:
    path = alpaca.assets_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({s: [name, "NYSE"] for s, name in listed.items()}))


@pytest.mark.anyio
async def test_what_only_alpaca_has_is_added_by_exact_symbol(
    context: ApplicationContext,
) -> None:
    root = context.paths.data_root
    saved_lists(root)
    async with client(context, page.Refreshes(context)) as api:

        async def symbols(market: str, **params: str) -> list[dict[str, object]]:
            found = await api.get(f"/instruments/markets/{market}", params=params)
            return found.json()["rows"]

        before = {r["symbol"] for r in await symbols("stocks")}
        assert not (await api.get("/instruments/markets/stocks")).json()["alpaca"]
        alpaca_has(
            root,
            {
                "AAPL": "Apple Inc.",
                "AAPLX": "Apple Inc. look-alike",
                "NEWCO": "Newco Holdings",
                "NEWF": "Newco Growth ETF",
                "SPY": "SPDR S&P 500 ETF Trust",
            },
        )
        rows = await symbols("stocks")
        added = {r["symbol"] for r in rows if r["from_alpaca"]}
        # A similar name is another instrument, and a known symbol is not repeated.
        assert added == {"AAPLX", "NEWCO"}
        assert {r["symbol"] for r in rows} == before | added
        assert [r["symbol"] for r in await symbols("etfs") if r["from_alpaca"]] == ["NEWF"]
        narrowed = await symbols("stocks", alpaca="1")
        assert {r["symbol"] for r in narrowed} == {"AAPL", "AAPLX", "NEWCO"}
        (apple,) = [r for r in narrowed if r["symbol"] == "AAPL"]
        assert apple["massive"] and apple["data"] == "order" and not apple["from_alpaca"]
        details = await api.get("/instruments/markets/stocks/details", params={"symbol": "NEWCO"})
        assert details.json()["get"]["alpaca"] == "/get-data?kind=bars&i=stock%7CNEWCO"


def test_without_both_lists_nothing_is_called_missing(context: ApplicationContext) -> None:
    root = context.paths.data_root
    saved_lists(root)
    finance_database.path_of(root, "etfs").unlink()
    alpaca_has(root, {"NEWCO": "Newco Holdings"})
    assert markets.Snapshot(root, "stocks").row("NEWCO") is None
    # A list saved by an earlier version names no one, and still says what Alpaca has.
    alpaca.assets_file(root).write_text('["AAPL"]')
    assert alpaca.named(root) == {} and alpaca.assets(root) == {"AAPL"}
