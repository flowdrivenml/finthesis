"""Small invented files shaped like FinanceDatabase's."""

import io
from collections.abc import Mapping, Sequence

import httpx
import polars as pl

from forge.instruments import finance_database as fd

_STOCK = (
    "symbol", "name", "summary", "currency", "sector", "industry", "exchange", "mic", "market",
    "country", "market_cap", "isin", "figi", "shareclass_figi", "delisted",
)  # fmt: skip


def stock(
    symbol: str,
    mic: str,
    country: str | None,
    share: str | None = None,
    *,
    name: str = "",
    isin: str | None = None,
    size: str | None = None,
    delisted: bool = False,
) -> dict[str, object]:
    row: dict[str, object] = {column: None for column in _STOCK}
    row |= {"symbol": symbol, "name": name or f"{share or symbol} Company", "mic": mic}
    row |= {"country": country, "shareclass_figi": share, "isin": isin, "market_cap": size}
    return row | {"currency": "USD", "summary": "A long text.", "delisted": delisted}


# The seven companies whose main listing has to be right, with their other listings.
SEVEN = [
    stock("AAPL", "XNAS", "United States", "apple", size="Mega Cap"),
    stock("APC.DE", "XETR", "United States", "apple"),
    stock("AAPL.MX", "XMEX", "United States", "apple"),
    stock("MSFT", "XNAS", "United States", "microsoft"),
    stock("MSF.F", "XFRA", "United States", "microsoft"),
    stock("ASML", "XNAS", "Netherlands", "asml-new-york"),
    stock("ASMF.F", "XFRA", "Netherlands", "asml-new-york"),
    stock("ASML.AS", "XAMS", "Netherlands", "asml-home"),
    stock("ASMLF", "OTCM", "Netherlands", "asml-home"),
    stock("SIE.HM", "XHAM", "Germany", "siemens"),
    stock("SIE.F", "XFRA", "Germany", "siemens"),
    stock("SIE.DE", "XETR", "Germany", "siemens"),
    stock("SAP.HM", "XHAM", "Germany", "sap"),
    stock("SAP.DE", "XETR", "Germany", "sap"),
    stock("SAP", "XNYS", "Germany", "sap-new-york"),
    stock("HSBA.L", "XLON", "United Kingdom", "hsbc"),
    stock("HBC1.F", "XFRA", "United Kingdom", "hsbc"),
    stock("0005.HK", "XHKG", "United Kingdom", "hsbc"),
    stock("7203.T", "XJPX", "Japan", "toyota"),
    stock("TYT.L", "XLON", "Japan", "toyota"),
    stock("TOM.F", "XFRA", "Japan", "toyota"),
]


def parquet(rows: Sequence[Mapping[str, object]]) -> bytes:
    buffer = io.BytesIO()
    pl.DataFrame(list(rows), infer_schema_length=None).write_parquet(buffer)
    return buffer.getvalue()


def serve(files: Mapping[str, bytes]) -> tuple[httpx.MockTransport, list[str]]:
    """Answers only for the named lists, and keeps every address asked for."""
    asked: list[str] = []
    addresses = {fd.URL.format(fd.FILES[market]): content for market, content in files.items()}

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        content = addresses.get(str(request.url))
        return httpx.Response(404) if content is None else httpx.Response(200, content=content)

    return httpx.MockTransport(answer), asked
