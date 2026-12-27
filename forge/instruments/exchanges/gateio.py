"""Gate.io: spot, perpetuals, delivery futures and options, each its own list."""

from decimal import Decimal

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed, without
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    decimal,
    exact,
    positive,
    records,
    required,
    seconds,
    step,
    text,
)

_URL = "https://api.gateio.ws/api/v4/"
_PAGE = 100
_STATUS = {
    "tradable": "trading",
    "untradable": "paused",
    "trading": "trading",
    "prelaunch": "upcoming",
    "delisting": "trading",
    "delisted": "delisted",
    "circuit_breaker": "paused",
}
# Prices, positions and counters that the contract lists carry along.
_LIVE = frozenset(
    (
        "last_price",
        "mark_price",
        "index_price",
        "funding_rate",
        "funding_rate_indicative",
        "funding_next_apply",
        "trade_size",
        "position_size",
        "trade_id",
        "orderbook_id",
        "long_users",
        "short_users",
        "basis_rate",
        "basis_value",
        "settle_price",
        "underlying_price",
        "mark_price_up",
        "mark_price_down",
    )
)


async def _list(api: Api, path: str, params: dict[str, str] | None = None) -> list[Item]:
    return [Item(raw, {}) for raw in records(await api.get(_URL + path, params))]


def _paged(settle: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        found: list[Item] = []
        names: set[object] = set()
        while True:
            page = await _list(
                api, f"futures/{settle}/contracts", {"limit": str(_PAGE), "offset": str(len(found))}
            )
            new = {item.raw.get("name") for item in page}
            if page and new <= names:
                raise ValueError("Gate.io repeated a page.")
            names |= new
            found += page
            if len(page) < _PAGE:
                return found

    return fetch


async def _spot(api: Api) -> list[Item]:
    return await _list(api, "spot/currency_pairs")


async def _delivery(api: Api) -> list[Item]:
    return await _list(api, "delivery/usdt/contracts")


async def _options(api: Api) -> list[Item]:
    underlyings = records(await api.get(_URL + "options/underlyings"))
    if not underlyings:
        raise ValueError("Gate.io listed no option underlyings.")
    return [
        item
        for underlying in underlyings
        for item in await _list(
            api, "options/contracts", {"underlying": required(underlying.get("name"))}
        )
    ]


def _fee(percent: object) -> Decimal | None:
    number = exact(percent)
    return None if number is None else exact(number / 100)


def _spot_row(item: Item) -> Row:
    raw = item.raw
    return described(
        "spot",
        required(raw.get("id")),
        required(raw.get("base")),
        quote=text(raw.get("quote")),
        status=_STATUS.get(str(raw.get("trade_status"))),
        listed=seconds(raw.get("buy_start")),
        delisted=seconds(raw.get("delisting_time")),
        price_step=step(raw.get("precision")),
        size_step=step(raw.get("amount_precision")),
        smallest_order=positive(raw.get("min_base_amount")),
        smallest_order_value=positive(raw.get("min_quote_amount")),
        # One public rate, given in percent.
        maker_fee=_fee(raw.get("fee")),
        taker_fee=_fee(raw.get("fee")),
    )


def _parse(section: str, item: Item) -> Row:
    if section == "spot":
        return _spot_row(item)
    raw = item.raw
    symbol = required(raw.get("name"))
    option = section == "options"
    pair = required(raw.get("underlying")) if raw.get("underlying") else symbol
    base, _, quote = pair.partition("_")
    if section == "futures_usdt":
        kind, settle = "perpetual", "USDT"
    elif section == "futures_btc":
        kind, settle = "perpetual", "BTC"
    elif section == "delivery_usdt":
        kind, settle = "future", "USDT"
    else:
        kind, settle = "option", quote
    if option:
        status = "trading" if raw.get("is_active") is True else None
    elif "status" in raw:
        status = _STATUS.get(str(raw.get("status")))
    else:
        # Delivery contracts have no status: listed means trading.
        status = "trading"
    # Zero on coin-settled contracts does not mean a size of nothing.
    size = positive(raw.get("multiplier" if option else "quanto_multiplier"))
    funding = decimal(raw.get("funding_interval"))
    return described(
        kind,
        symbol,
        required(base),
        quote=quote or None,
        settle=settle or None,
        status=status,
        listed=seconds(raw.get("create_time")),
        expires=seconds(raw.get("expiration_time" if option else "expire_time")),
        strike=positive(raw.get("strike_price")),
        option=("call" if raw.get("is_call") is True else "put") if option else None,
        price_step=positive(raw.get("order_price_round")),
        # Whole contracts, unless the contract allows parts of one and does not say how small.
        size_step=None if raw.get("enable_decimal") is True else Decimal(1),
        smallest_order=positive(raw.get("order_size_min")),
        contract_size=size,
        contract_size_unit=base if size else None,
        max_leverage=positive(raw.get("leverage_max")),
        funding_hours=positive(funding / 3600) if funding else None,
        maker_fee=exact(raw.get("maker_fee_rate")),
        taker_fee=exact(raw.get("taker_fee_rate")),
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    if section == "options":
        record = {k: v for k, v in record.items() if not k.startswith(("bid1_", "ask1_"))}
    return without(record, _LIVE)


GATEIO = Exchange(
    "gateio",
    fixed(
        {
            "spot": _spot,
            "futures_usdt": _paged("usdt"),
            "futures_btc": _paged("btc"),
            "delivery_usdt": _delivery,
            "options": _options,
        }
    ),
    _parse,
    _stable,
    keys=("name", "id"),
)
