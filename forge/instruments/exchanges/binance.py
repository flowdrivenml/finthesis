"""Binance: four lists, spot, USD-M, COIN-M and options."""

from decimal import Decimal

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    array,
    milliseconds,
    obj,
    positive,
    records,
    required,
    text,
)

_URLS = {
    "spot": "https://api.binance.com/api/v3/exchangeInfo",
    "usdm": "https://fapi.binance.com/fapi/v1/exchangeInfo",
    "coinm": "https://dapi.binance.com/dapi/v1/exchangeInfo",
    "option": "https://eapi.binance.com/eapi/v1/exchangeInfo",
}
_STATUS = {
    "TRADING": "trading",
    "PENDING_TRADING": "upcoming",
    "BREAK": "paused",
    "HALT": "paused",
    "SETTLING": "paused",
    "PRE_SETTLE": "paused",
    "PRE_DELIVERING": "paused",
    "DELIVERING": "paused",
    # Options on traditional assets while their market is shut.
    "CLOSED_MARKET": "trading",
}
_PERPETUAL = ("PERPETUAL", "TRADIFI_PERPETUAL")
_QUARTERS = ("CURRENT_MONTH", "NEXT_MONTH", "CURRENT_QUARTER", "NEXT_QUARTER")


def _section(name: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        answer = obj(await api.get(_URLS[name]))
        if name != "option":
            return [Item(raw, {}) for raw in records(answer.get("symbols"))]
        # Options name their coins only through the list of underlyings.
        underlyings = {str(c.get("underlying")): c for c in records(answer.get("optionContracts"))}
        return [
            Item(raw, underlyings.get(str(raw.get("underlying")), {}))
            for raw in records(answer.get("optionSymbols"))
        ]

    return fetch


def _type(section: str, contract: str) -> str:
    if section in ("spot", "option"):
        return section
    if contract in _PERPETUAL:
        return "perpetual"
    return "future" if contract.removesuffix("_DELIVERING").strip() in _QUARTERS else "other"


def _parse(section: str, item: Item) -> Row:
    raw = item.raw
    option = section == "option"
    names = item.beside if option else raw
    kind = _type(section, str(raw.get("contractType")))
    filters = {str(f.get("filterType")): f for f in map(obj, array(raw.get("filters")))}
    lot = filters.get("LOT_SIZE", {})
    notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
    base = required(names.get("baseAsset"))
    size: Decimal | None = None
    unit = None
    if section == "coinm":
        size, unit = positive(raw.get("contractSize")), "USD"
    elif option:
        size, unit = positive(raw.get("unit")), base
    expires = None
    if kind == "future":
        expires = milliseconds(raw.get("deliveryDate"))
    elif kind == "option":
        expires = milliseconds(raw.get("expiryDate"))
    return described(
        kind,
        required(raw.get("symbol")),
        base,
        quote=text(names.get("quoteAsset")),
        settle=(
            None
            if section == "spot"
            else text(names.get("settleAsset") if option else raw.get("marginAsset"))
        ),
        status=_STATUS.get(str(raw.get("contractStatus" if section == "coinm" else "status"))),
        listed=milliseconds(raw.get("onboardDate")),
        expires=expires,
        strike=positive(raw.get("strikePrice")),
        option={"CALL": "call", "PUT": "put"}.get(str(raw.get("side"))),
        price_step=positive(filters.get("PRICE_FILTER", {}).get("tickSize")),
        size_step=positive(lot.get("stepSize")),
        smallest_order=positive(lot.get("minQty", raw.get("minQty"))),
        smallest_order_value=positive(notional.get("minNotional", notional.get("notional"))),
        contract_size=size,
        contract_size_unit=unit if size else None,
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    if section != "option":
        return record
    kept = dict(record)
    # The accepted price range of an option moves with its market.
    kept["filters"] = [
        {k: v for k, v in obj(f).items() if k not in ("minPrice", "maxPrice")}
        for f in array(record.get("filters"))
    ]
    # Says whether the market of the underlying is open right now.
    if record.get("status") in ("TRADING", "CLOSED_MARKET"):
        del kept["status"]
    return kept


BINANCE = Exchange("binance", fixed({name: _section(name) for name in _URLS}), _parse, _stable)
