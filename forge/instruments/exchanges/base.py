"""What each exchange file provides. Everything else is shared."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

import httpx

from forge.instruments.model import Item, Row
from forge.instruments.values import coin, parse
from forge.shared.http.client import HttpClient

# Binance's spot list alone is about 20 MB.
_LIMIT = 128 * 1024**2


class Api:
    """Public requests only. Numbers in answers keep their exact text."""

    def __init__(self, http: HttpClient) -> None:
        self.http = http
        self._shared: dict[str, asyncio.Task[object]] = {}

    async def get(
        self, url: str, params: Mapping[str, str] | None = None, *, small: bool = False
    ) -> object:
        """A small answer is read whole, so that of a refusal can be read too."""
        response = await self.http.get(
            url, params=params, max_response_bytes=None if small else _LIMIT
        )
        return parse(response.content)

    async def post(self, url: str, body: Mapping[str, str]) -> object:
        response = await self.http.post(
            url, json=dict(body), retry_safe=True, max_response_bytes=_LIMIT
        )
        return parse(response.content)

    async def once(self, key: str, request: Callable[[], Awaitable[object]]) -> object:
        """One answer that several sections are read from."""
        task = self._shared.get(key)
        if task is None:
            task = self._shared[key] = asyncio.ensure_future(request())
        return await task


type Fetch = Callable[[Api], Awaitable[list[Item]]]


@dataclass(frozen=True)
class Exchange:
    name: str
    # The names of the sections and how each is fetched. A failed lookup of the
    # names fails only the sections it would have named.
    sections: Callable[[Api], Awaitable[dict[str, Fetch]]]
    # The common columns of one record, or None for a record that is left out on purpose.
    parse: Callable[[str, Item], Row | None]
    # The record as it is kept: the exchange's own, without live values.
    stable: Callable[[str, dict[str, object]], dict[str, object]]
    # The field that names a record, to protect an unreadable one from looking delisted.
    keys: tuple[str, ...] = ("symbol",)
    requests_per_second: float = 4.0
    # Answers that mean "try again" or "no" and are not HTTP errors.
    errors: tuple[type[Exception], ...] = (httpx.HTTPError,)


def fixed(sections: dict[str, Fetch]) -> Callable[[Api], Awaitable[dict[str, Fetch]]]:
    async def names(api: Api) -> dict[str, Fetch]:
        return sections

    return names


def items(found: list[dict[str, object]], **beside: object) -> list[Item]:
    return [Item(raw, dict(beside)) for raw in found]


def without(record: dict[str, object], names: frozenset[str]) -> dict[str, object]:
    return {key: value for key, value in record.items() if key not in names}


def described(
    type_: str, symbol: str, base: str | None, *, thousands: bool = False, **columns: object
) -> Row:
    """The columns that follow from the base, and the rest as given."""
    name, multiplier = coin(base, thousands=thousands) if base else (None, None)
    return {
        "type": type_,
        "symbol": symbol,
        "base": base,
        "coin": name,
        "coin_multiplier": multiplier,
        **columns,
    }
