"""Bitget: the v3 list, which is the one that has coin-settled futures."""

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    exact,
    milliseconds,
    obj,
    positive,
    records,
    required,
    step,
    text,
)

_URL = "https://api.bitget.com/api/v3/market/instruments"
_SECTIONS = ("SPOT", "USDT-FUTURES", "USDC-FUTURES", "COIN-FUTURES")
_STATUS = {
    "online": "trading",
    "listed": "upcoming",
    "maintain": "paused",
    "halt": "paused",
    "limit_open": "paused",
    "restrictedAPI": "paused",
    "offline": "delisted",
}


def _section(name: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        answer = obj(await api.get(_URL, {"category": name}))
        if answer.get("code") != "00000":
            raise ValueError(f"Bitget answered: {answer.get('msg')}")
        return [Item(raw, {}) for raw in records(answer.get("data"))]

    return fetch


def _parse(section: str, item: Item) -> Row:
    raw = item.raw
    spot = section == "SPOT"
    base = required(raw.get("baseCoin"))
    kind = "spot" if spot else "perpetual" if raw.get("type") == "perpetual" else "future"
    if not spot and raw.get("type") not in ("perpetual", "delivery"):
        kind = "other"
    settle = None
    if not spot:
        settle = base if section == "COIN-FUTURES" else section.split("-")[0]
    return described(
        kind,
        required(raw.get("symbol")),
        base,
        quote=text(raw.get("quoteCoin")),
        settle=settle,
        status=_STATUS.get(str(raw.get("status"))),
        listed=milliseconds(raw.get("launchTime")),
        expires=milliseconds(raw.get("deliveryTime")) if kind == "future" else None,
        delisted=milliseconds(raw.get("offTime")),
        price_step=(
            step(raw.get("pricePrecision")) if spot else positive(raw.get("priceMultiplier"))
        ),
        size_step=(
            step(raw.get("quantityPrecision")) if spot else positive(raw.get("quantityMultiplier"))
        ),
        smallest_order=positive(raw.get("minOrderQty")),
        smallest_order_value=positive(raw.get("minOrderAmount")),
        max_leverage=positive(raw.get("maxLeverage")),
        funding_hours=positive(raw.get("fundInterval")),
        maker_fee=exact(raw.get("makerFeeRate")),
        taker_fee=exact(raw.get("takerFeeRate")),
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    return record


BITGET = Exchange("bitget", fixed({name: _section(name) for name in _SECTIONS}), _parse, _stable)
