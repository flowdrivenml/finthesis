"""Bybit: https://bybit-exchange.github.io/docs/v5/market/instrument"""

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed, items
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    decimal,
    milliseconds,
    obj,
    positive,
    records,
    required,
    text,
)

_URL = "https://api.bybit.com/v5/market/instruments-info"
_STATUS = {
    "Trading": "trading",
    "PreLaunch": "upcoming",
    "PendingOpen": "upcoming",
    "Delivering": "paused",
    "Settling": "paused",
}
_TYPES = {
    "LinearPerpetual": "perpetual",
    "InversePerpetual": "perpetual",
    "LinearFutures": "future",
    "InverseFutures": "future",
}


async def _pages(api: Api, params: dict[str, str]) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    cursors: set[str] = set()
    cursor = ""
    while True:
        answer = obj(await api.get(_URL, params | ({"cursor": cursor} if cursor else {})))
        if answer.get("retCode") != "0":
            raise ValueError(f"Bybit answered: {answer.get('retMsg')}")
        result = obj(answer.get("result"))
        page = records(result.get("list"))
        # An empty answer, such as no upcoming contracts, names no category.
        if page and result.get("category") != params["category"]:
            raise ValueError("Bybit answered with a different category.")
        found.extend(page)
        cursor = str(result.get("nextPageCursor") or "")
        if not cursor:
            return found
        if cursor in cursors:
            raise ValueError("Bybit repeated a page.")
        cursors.add(cursor)


def _section(name: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        params = {"category": name}
        if name != "spot":
            params["limit"] = "1000"
        if name == "option":
            params["baseCoin"] = "All"
        found = await _pages(api, params)
        if name in ("linear", "inverse"):
            listed = {record.get("symbol") for record in found}
            upcoming = await _pages(api, params | {"status": "PreLaunch"})
            found += [record for record in upcoming if record.get("symbol") not in listed]
        return items(found)

    return fetch


def _parse(section: str, item: Item) -> Row:
    raw = item.raw
    symbol = required(raw.get("symbol"))
    lot, price = obj(raw.get("lotSizeFilter")), obj(raw.get("priceFilter"))
    kind = (
        section
        if section in ("spot", "option")
        else _TYPES.get(str(raw.get("contractType")), "other")
    )
    status = _STATUS.get(str(raw.get("status")))
    delivery = milliseconds(raw.get("deliveryTime"))
    if raw.get("status") == "Closed":
        status = "delisted"
    funding = decimal(raw.get("fundingInterval"))
    strike = symbol.split("-")[2] if section == "option" else None
    return described(
        kind,
        symbol,
        required(raw.get("baseCoin")),
        quote=text(raw.get("quoteCoin")),
        settle=None if section == "spot" else text(raw.get("settleCoin")),
        status=status,
        listed=milliseconds(raw.get("launchTime")),
        expires=delivery if kind in ("future", "option") else None,
        # On a perpetual the same field says when it will be delisted.
        delisted=delivery if kind == "perpetual" else None,
        strike=positive(strike),
        option={"Call": "call", "Put": "put"}.get(str(raw.get("optionsType"))),
        price_step=positive(price.get("tickSize")),
        size_step=positive(lot.get("basePrecision" if section == "spot" else "qtyStep")),
        smallest_order=positive(lot.get("minOrderQty")),
        smallest_order_value=positive(
            lot.get("minOrderAmt" if section == "spot" else "minNotionalValue")
        ),
        max_leverage=positive(obj(raw.get("leverageFilter")).get("maxLeverage")),
        funding_hours=positive(funding / 60) if funding else None,
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    return record


BYBIT = Exchange(
    "bybit",
    fixed({name: _section(name) for name in ("spot", "linear", "inverse", "option")}),
    _parse,
    _stable,
)
