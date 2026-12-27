"""Hyperliquid: the main perpetuals, each other dex's perpetuals, and spot.

The requests that also carry prices (`...AndAssetCtxs`) are not used.
"""

from forge.instruments.exchanges.base import Api, Exchange, Fetch, described
from forge.instruments.model import Item, Row
from forge.instruments.values import (
    array,
    obj,
    positive,
    records,
    required,
    step,
    text,
)

_URL = "https://api.hyperliquid.xyz/info"


async def _info(api: Api, kind: str, **more: str) -> object:
    return await api.once(
        f"{kind}:{more.get('dex', '')}", lambda: api.post(_URL, {"type": kind, **more})
    )


async def _tokens(api: Api) -> dict[str, dict[str, object]]:
    answer = obj(await _info(api, "spotMeta"))
    return {str(token.get("index")): token for token in records(answer.get("tokens"))}


def _perpetuals(dex: str) -> Fetch:
    async def fetch(api: Api) -> list[Item]:
        answer = obj(await _info(api, "meta", **({"dex": dex} if dex else {})))
        universe = records(answer.get("universe"))
        # The answer names its collateral by the number of a spot token.
        collateral = answer.get("collateralToken")
        settle = None
        if collateral is not None:
            settle = text((await _tokens(api)).get(str(collateral), {}).get("name"))
        return [Item(raw, {"settle": settle}) for raw in universe]

    return fetch


async def _spot(api: Api) -> list[Item]:
    answer = obj(await _info(api, "spotMeta"))
    tokens = await _tokens(api)
    found: list[Item] = []
    for pair in records(answer.get("universe")):
        named = [tokens.get(str(index), {}) for index in array(pair.get("tokens"))]
        base, quote = (named + [{}, {}])[:2]
        # A pair is often only a number, such as @107: keep its tokens with it.
        found.append(Item(pair | {"baseToken": base, "quoteToken": quote}, {}))
    return found


async def _sections(api: Api) -> dict[str, Fetch]:
    sections: dict[str, Fetch] = {"perp": _perpetuals(""), "spot": _spot}
    try:
        dexes = records(await _info(api, "perpDexs"))
    except Exception as error:  # noqa: BLE001 -- reported as that section's failure

        async def failed(api: Api, error: Exception = error) -> list[Item]:
            raise error

        return sections | {"perp:*": failed}
    # The first entry is empty: it stands for the main list.
    for dex in dexes:
        if name := text(dex.get("name")):
            sections[f"perp:{name}"] = _perpetuals(name)
    return sections


def _parse(section: str, item: Item) -> Row:
    raw = item.raw
    if section == "spot":
        base = obj(raw.get("baseToken"))
        return described(
            "spot",
            required(raw.get("name")),
            required(base.get("name")),
            thousands=True,
            quote=text(obj(raw.get("quoteToken")).get("name")),
            size_step=step(base.get("szDecimals")),
        )
    symbol = required(raw.get("name"))
    return described(
        "perpetual",
        symbol,
        symbol.split(":", 1)[-1],
        thousands=True,
        # Prices are in US dollars on every perpetual list.
        quote="USD",
        settle=item.beside.get("settle"),
        status="delisted" if raw.get("isDelisted") is True else "trading",
        size_step=step(raw.get("szDecimals")),
        max_leverage=positive(raw.get("maxLeverage")),
    )


def _stable(section: str, record: dict[str, object]) -> dict[str, object]:
    return record


HYPERLIQUID = Exchange(
    "hyperliquid", _sections, _parse, _stable, keys=("name",), requests_per_second=2.0
)
