"""The stock, ETF, index and forex tabs of the Instruments page."""

from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlencode

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from forge.instruments import alpaca, finance_database, markets, places
from forge.instruments import details as words
from forge.instruments.browse import Saved as CryptoSaved
from forge.instruments.browse import Wanted as CryptoWanted
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import alpaca as account
from forge.studio import mine
from forge.studio.data_sources import no_data_file

_PAGE = 100
type Market = Literal["stocks", "etfs", "indices", "forex"]
_LABELS = {"crypto": "Crypto", "stocks": "Stocks", "etfs": "ETFs", "indices": "Indices",
           "forex": "Forex"}  # fmt: skip
_CALLS: dict[str, Literal["equity", "etf", "index", "currency"]] = {
    "stocks": "equity",
    "etfs": "etf",
    "indices": "index",
    "forex": "currency",
}
_GET = {
    "stocks": "Get the list of stocks. It is about 14 MB and needs no account.",
    "etfs": "Get the list of ETFs. It is about 1 MB and needs no account.",
    "indices": "Get the list of indices. It is about 1 MB and needs no account.",
    "forex": "Get the list of currency pairs. It is small and needs no account.",
}
_CAN = {
    "stocks": "Daily bars with volume, through OpenBB. Short intervals only for recent days.",
    "etfs": "Daily bars with volume, through OpenBB. Short intervals only for recent days.",
    "indices": "Daily bars, through OpenBB. An index is not traded, so volume may be missing.",
    "forex": "Daily bars, through OpenBB. Forex has no central exchange, so there is no real "
    "volume.",
}
_ALPACA = "1-minute to daily bars with volume, from 2016, through Alpaca."
_STATUS = {"trading": "Listed", "delisted": "Delisted", "removed": "No longer in the list"}
_SHORT = {"United States": "US", "United Kingdom": "UK"}
# Prices that are often given in hundredths of the currency named.
_HUNDREDTHS = {"GBP": "pence", "GBp": "pence", "ZAC": "cents", "ILA": "agorot"}


class MarketTab(BaseModel):
    market: str
    label: str
    # Rows the tab shows, or exchanges for crypto. None until the list is saved.
    count: int | None = None
    # How many match the search.
    matching: int | None = None


class MarketFacetValue(BaseModel):
    value: str
    count: int


class MarketFacet(BaseModel):
    key: str
    label: str
    values: list[MarketFacetValue]


class MarketColumn(BaseModel):
    key: str
    label: str
    about: str
    example: str


class MarketRow(BaseModel):
    symbol: str
    name: str
    # Listings of the company beyond this one.
    others: int = 0
    # How data of it can be had: ordered here, or from OpenBB's page.
    data: Literal["order", "page"] = "page"
    status: str | None = None
    shown: dict[str, str] = Field(default_factory=dict[str, str])
    # Named by Alpaca's list only.
    from_alpaca: bool = False
    # A listed US stock or ETF, so a person with a Massive key can try it there.
    massive: bool = False


class MarketList(BaseModel):
    market: str
    # False until the list has been downloaded.
    listed: bool
    get: str
    updated: str | None
    rows: list[MarketRow]
    total: int
    page: int
    pages: int
    columns: list[MarketColumn]
    facets: list[MarketFacet]
    # Whether Alpaca's list is here, so the tab can be narrowed to it.
    alpaca: bool = False
    continents: dict[str, list[str]]


class MarketListing(BaseModel):
    symbol: str
    label: str
    delisted: bool


class MarketDetail(BaseModel):
    name: str
    value: str


class MarketGet(BaseModel):
    text: str
    call: Literal["equity", "etf", "index", "currency"]
    # The symbol OpenBB is asked for.
    symbol: str
    notes: list[str]
    # Get data with Alpaca filled in, for a US stock or ETF. OpenBB is then second.
    alpaca: str | None = None


class MarketDetails(BaseModel):
    name: str
    symbol: str
    get: MarketGet
    details: list[MarketDetail]
    listings: list[MarketListing]
    list_date: str | None


class MarketGetResult(BaseModel):
    market: str
    ok: bool
    count: int
    message: str


class MarketGetRequest(BaseModel):
    market: Market


def _plain(key: str, value: object) -> str:
    if value is None or value == "":
        return "—"
    return _STATUS.get(str(value), str(value)) if key == "status" else str(value)


def _shown(row: dict[str, object], key: str) -> str:
    """A cell as people read it."""
    if key == "listed_in_country" and row[key]:
        country = str(row[key])
        return f"{row['exchange_name']}, {_SHORT.get(country, country)}"
    return _plain(key, row[key])


def _example(found: pl.DataFrame, key: str) -> str:
    """A real value from the top of the list."""
    for row in found.head(50).iter_rows(named=True):
        if row[key] not in (None, ""):
            return _shown(row, key)
    return "—"


def _openbb_symbol(market: str, row: dict[str, object]) -> str:
    """Forex by its two currencies: the list's symbols are uneven ("JPY=X")."""
    if market == "forex" and row["base"] and row["quote"]:
        return f"{row['base']}{row['quote']}"
    return str(row["symbol"])


def _american(market: str, row: dict[str, object], listed: frozenset[str]) -> bool:
    """Whether Alpaca has it. Before a key is saved its list is not known; Studio asks for one."""
    return (
        market in mine.SHARES
        and row["listed_in_country"] == "United States"
        and (not listed or alpaca.symbol_of(str(row["symbol"])) in listed)
    )


def _massive(market: str, row: dict[str, object]) -> bool:
    return (
        market in mine.SHARES
        and row["listed_in_country"] == "United States"
        and row["mic"] != places.OVER_THE_COUNTER
        and row["status"] == "trading"
    )


def router(
    context: ApplicationContext,
    crypto: CryptoSaved,
    own: mine.Mine,
    brokerage: account.Alpaca,
) -> APIRouter:
    api = APIRouter(prefix="/markets")
    root = context.paths.data_root
    saved = own.shares

    def label(market: str, key: str) -> tuple[str, str]:
        return words.catalogue().lists[market, key]

    def wanted(market: str, request: Request) -> markets.Wanted:
        params = request.query_params
        filters: list[tuple[str, str, str]] = []
        for item in params.getlist("f"):
            key, op, *rest = [*item.split("~", 2), "", ""][:3]
            text = rest[0] if rest else ""
            if op not in ("is", "contains"):
                raise HTTPException(422, f"Unknown comparison: {op}")
            if text:
                filters.append((key, op, text))
        chosen = {
            key: tuple(values) for key in markets.FILTERS[market] if (values := params.getlist(key))
        }
        return markets.Wanted(
            market,
            search=params.get("search", ""),
            any_of=chosen,
            filters=tuple(filters),
            delisted=params.get("delisted") == "1",
            only=_only(params.get("view", ""), market),
            at_alpaca=alpaca.assets(root) or None
            if params.get("alpaca") == "1" and market in mine.SHARES
            else None,
            sort=params.get("sort", ""),
            descending=params.get("desc") == "1",
        )

    def _only(view: str, market: str) -> frozenset[str] | None:
        if view not in ("saved", "mine"):
            return None
        return frozenset(symbol for _, _, symbol in own.only(view, market) or ())

    def exists(market: str) -> bool:
        return finance_database.path_of(root, market).exists()

    @api.get("")
    def tabs(search: str = "") -> list[MarketTab]:
        current = crypto.snapshot()
        exchanges = len(set(current.rows["exchange"])) if current.rows.height else 0
        found = [MarketTab(market="crypto", label="Crypto", count=exchanges or None)]
        if search.strip() and current.rows.height:
            listing = current.listing(CryptoWanted(search=search))
            found[0].matching = listing.total
        for market in markets.FILTERS:
            tab = MarketTab(market=market, label=_LABELS[market])
            if exists(market):
                snapshot = saved.snapshot(market)
                tab.count = snapshot.count(markets.Wanted(market))
                if search.strip():
                    tab.matching = snapshot.count(markets.Wanted(market, search=search))
            found.append(tab)
        return found

    @api.post("/get")
    async def get(body: MarketGetRequest) -> MarketGetResult:
        """Only when the user presses the button."""
        (result,) = await finance_database.fetch(
            root, [body.market], settings=context.settings.http
        )
        message = result.message
        # The same click brings Alpaca's list up to date, when a key is saved.
        if body.market in mine.SHARES and (key := brokerage.key()):
            try:
                await alpaca.fetch_assets(
                    root, key, settings=context.settings.http, transport=brokerage.transport
                )
            except (FinThesisError, OSError) as error:
                message = f"{message} Alpaca's list was not updated: {error}"
        return MarketGetResult(
            market=result.market, ok=result.ok, count=result.count, message=message
        )

    @api.get("/{market}")
    def listing(
        market: Market,
        request: Request,
        column: Annotated[list[str] | None, Query()] = None,
        page: Annotated[int, Query(ge=1)] = 1,
    ) -> MarketList:
        snapshot = saved.snapshot(market)
        keys = [k for k in (column or markets.FILTERS[market]) if k in markets.COLUMNS[market]]
        try:
            query = wanted(market, request)
            found = snapshot.select(query)
            facets = [
                MarketFacet(
                    key=key,
                    label=label(market, key)[0],
                    values=[
                        MarketFacetValue(value=value, count=count)
                        for value, count in snapshot.facet(query, key)
                    ],
                )
                for key in markets.FILTERS[market]
            ]
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        pages = max(1, -(-found.height // _PAGE))
        page = min(page, pages)
        theirs = alpaca.assets(root)
        rows = [
            MarketRow(
                symbol=row["symbol"],
                name=row["name"],
                others=int(row["listings"]) - 1,
                data="order" if _american(market, row, theirs) else "page",
                status=row["status"],
                from_alpaca=row["added_by"] == "Alpaca",
                massive=_massive(market, row),
                shown={key: _shown(row, key) for key in keys},
            )
            for row in found.slice((page - 1) * _PAGE, _PAGE).iter_rows(named=True)
        ]
        updated = snapshot.meta.get("updated")
        return MarketList(
            market=market,
            listed=exists(market),
            get=_GET[market],
            updated=str(updated) if updated else None,
            rows=rows,
            total=found.height,
            page=page,
            pages=pages,
            columns=[
                MarketColumn(
                    key=key,
                    label=label(market, key)[0],
                    about=label(market, key)[1],
                    example=_example(found, key),
                )
                for key in markets.COLUMNS[market]
            ],
            facets=facets,
            alpaca=market in mine.SHARES and bool(theirs),
            continents={name: list(c) for name, c in places.CONTINENTS.items()},
        )

    @api.get("/{market}/details")
    def details(market: Market, symbol: str) -> MarketDetails:
        snapshot = saved.snapshot(market)
        found = snapshot.listings_of(symbol)
        row = next((r for r in found.iter_rows(named=True) if r["symbol"] == symbol), None)
        if row is None:
            raise HTTPException(404, "This instrument is not in the list.")
        openbb = _openbb_symbol(market, row)
        notes: list[str] = []
        if (unit := _HUNDREDTHS.get(str(row["currency"]))) is not None:
            notes.append(f"Prices here may be in {unit}, not whole units. Nothing is converted.")
        nothing = _nothing_found(_CALLS[market], openbb)
        if nothing:
            notes.append(f"No data was found on {nothing}.")
        updated = snapshot.meta.get("updated")
        theirs = None
        if _american(market, row, alpaca.assets(root)):
            query = urlencode({"kind": "bars", "i": f"stock|{alpaca.symbol_of(row['symbol'])}"})
            theirs = f"/get-data?{query}"
        return MarketDetails(
            name=row["name"],
            symbol=row["symbol"],
            get=MarketGet(
                text=_ALPACA if theirs else _CAN[market],
                call=_CALLS[market],
                symbol=openbb,
                notes=notes,
                alpaca=theirs,
            ),
            details=[
                MarketDetail(name=label(market, key)[0], value=_shown(row, key))
                for key in markets.COLUMNS[market]
                if row[key] not in (None, "") and key != "symbol"
            ],
            listings=[
                MarketListing(
                    symbol=other["symbol"],
                    label=f"{other['symbol']} · {other['exchange_name'] or 'Unknown exchange'}"
                    f" · {other['currency'] or '—'}",
                    delisted=other["status"] == "delisted",
                )
                for other in found.iter_rows(named=True)
                if other["symbol"] != symbol
            ],
            list_date=f"{date.fromisoformat(str(updated)[:10]):%-d %b %Y}" if updated else None,
        )

    def _nothing_found(call: str, symbol: str) -> str | None:
        """The last day a notebook got nothing for this symbol."""
        try:
            lines = no_data_file(root).read_text().splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            parts = line.split(" ", 2)
            if len(parts) == 3 and parts[1:] == [call, symbol]:
                try:
                    return f"{date.fromisoformat(parts[0]):%-d %b}"
                except ValueError:
                    return None
        return None

    return api
