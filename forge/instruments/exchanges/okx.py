"""OKX: https://www.okx.com/docs-v5/en/#public-data-rest-api-get-instruments"""

from decimal import Decimal

import httpx

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described, fixed, without
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    array,
    exact,
    milliseconds,
    obj,
    parse,
    positive,
    records,
    required,
    text,
)

_URL = "https://www.okx.com/api/v5/public/"
_TYPES = {"SPOT": "spot", "SWAP": "perpetual", "FUTURES": "future", "OPTION": "option"}
_STATUS = {
    "live": "trading",
    "post_only": "trading",
    "preopen": "upcoming",
    "suspend": "paused",
    "rebase": "paused",
    "settling": "paused",
}
# What is left of the account's own position limit at this moment.
_LIVE = frozenset(("longPosRemainingQuota", "shortPosRemainingQuota"))


async def _data(
    api: Api, path: str, params: dict[str, str], *, small: bool = False
) -> list[object]:
    answer = obj(await api.get(_URL + path, params, small=small))
    if answer.get("code") != "0" or not isinstance(answer.get("data"), list):
        raise ValueError(f"OKX answered: {answer.get('msg')}")
    return array(answer.get("data"))


async def _family(api: Api, family: str) -> list[object]:
    try:
        params = {"instType": "OPTION", "instFamily": family}
        return await _data(api, "instruments", params, small=True)
    except httpx.HTTPStatusError as error:
        # Some listed underlyings have no options, and are answered with this error.
        if error.response.status_code == 400:
            answer = obj(parse(error.response.content))
            if answer.get("code") == "51000" and "instFamily" in str(answer.get("msg")):
                return []
        raise


def _section(name: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        if name != "OPTION":
            found = await _data(api, "instruments", {"instType": name})
        else:
            underlyings = await _data(api, "underlying", {"instType": "OPTION"})
            if not underlyings:
                raise ValueError("OKX listed no option underlyings.")
            found = [
                record
                for family in array(underlyings[0])
                for record in await _family(api, str(family))
            ]
        return [Item(raw, {}) for raw in records(found)]

    return fetch


def _parse(section: str, item: Item) -> Row | None:
    raw = item.raw
    if raw.get("state") == "test":
        return None
    symbol = required(raw.get("instId"))
    if section == "SPOT":
        base, quote = required(raw.get("baseCcy")), text(raw.get("quoteCcy"))
    else:
        base, _, rest = required(raw.get("uly")).partition("-")
        quote = rest.split("_")[0] or None
    value, times = exact(raw.get("ctVal")), exact(raw.get("ctMult"))
    size: Decimal | None = None
    if value is not None and section != "SPOT":
        size = exact(value * (times if times is not None else 1))
    return described(
        _TYPES[section],
        symbol,
        base,
        quote=quote,
        settle=None if section == "SPOT" else text(raw.get("settleCcy")),
        status=_STATUS.get(str(raw.get("state"))),
        listed=milliseconds(raw.get("listTime")),
        expires=milliseconds(raw.get("expTime")) if section in ("FUTURES", "OPTION") else None,
        strike=positive(raw.get("stk")),
        option={"C": "call", "P": "put"}.get(str(raw.get("optType"))),
        price_step=positive(raw.get("tickSz")),
        size_step=positive(raw.get("lotSz")),
        smallest_order=positive(raw.get("minSz")),
        contract_size=size,
        contract_size_unit=text(raw.get("ctValCcy")) if size is not None else None,
        max_leverage=positive(raw.get("lever")),
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    return without(record, _LIVE)


OKX = Exchange(
    "okx",
    fixed({name: _section(name) for name in _TYPES}),
    _parse,
    _stable,
    keys=("instId",),
)
