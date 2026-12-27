"""Deribit: one public list, read as futures, options and spot."""

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    exact,
    milliseconds,
    obj,
    positive,
    records,
    required,
    text,
)

_URL = "https://www.deribit.com/api/v2/public/get_instruments"
# Combinations of other instruments are left out.
_SECTIONS = ("future", "option", "spot")
_STATUS = {
    "open": "trading",
    "inactive": "paused",
    "locked": "paused",
    "halted": "paused",
    "settlement": "paused",
    "delivered": "expired",
    "archivized": "expired",
}


async def _all(api: Api) -> object:
    return await api.once("all", lambda: api.get(_URL, {"currency": "any", "expired": "false"}))


def _section(kind: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        found = records(obj(await _all(api)).get("result"))
        return [Item(raw, {}) for raw in found if raw.get("kind") == kind]

    return fetch


def _parse(section: str, item: Item) -> Row:
    raw = item.raw
    base = required(raw.get("base_currency"))
    perpetual = section == "future" and raw.get("settlement_period") == "perpetual"
    kind = "perpetual" if perpetual else section
    size = None if section == "spot" else positive(raw.get("contract_size"))
    unit = "USD" if section == "future" and raw.get("instrument_type") == "reversed" else base
    smallest = positive(raw.get("min_trade_amount"))
    return described(
        kind,
        required(raw.get("instrument_name")),
        base,
        quote=text(raw.get("counter_currency")),
        settle=None if section == "spot" else text(raw.get("settlement_currency")),
        status=_STATUS.get(str(raw.get("state"))),
        listed=milliseconds(raw.get("creation_timestamp")),
        # Perpetuals and spot carry a date in the year 3000.
        expires=(
            milliseconds(raw.get("expiration_timestamp")) if kind in ("future", "option") else None
        ),
        strike=positive(raw.get("strike")),
        option={"call": "call", "put": "put"}.get(str(raw.get("option_type"))),
        price_step=positive(raw.get("tick_size")),
        size_step=smallest,
        smallest_order=smallest,
        contract_size=size,
        contract_size_unit=unit if size else None,
        max_leverage=positive(raw.get("max_leverage")),
        maker_fee=exact(raw.get("maker_commission")),
        taker_fee=exact(raw.get("taker_commission")),
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    return record


DERIBIT = Exchange(
    "deribit",
    fixed({name: _section(name) for name in _SECTIONS}),
    _parse,
    _stable,
    keys=("instrument_name",),
    requests_per_second=1.0,
)
