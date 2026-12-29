"""Alpaca, with the person's own key. Read only.

Only these addresses are ever called: the list of assets on the paper-trading
host, and on the data host historical bars, trades, quotes and corporate
actions. There is no code for orders, positions or money. The key travels in the
request headers to those and nowhere else; redirects are
not followed, and it is never part of a message, a file or a dataset.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.client import HttpClient
from forge.shared.http.configured import open_configured_http_client

from . import store
from .values import array, obj

ASSETS = "https://paper-api.alpaca.markets/v2/assets"
BARS = "https://data.alpaca.markets/v2/stocks/bars"
TRADES = "https://data.alpaca.markets/v2/stocks/trades"
QUOTES = "https://data.alpaca.markets/v2/stocks/quotes"
ACTIONS = "https://data.alpaca.markets/v1/corporate-actions"
_ALLOWED = frozenset({ASSETS, BARS, TRADES, QUOTES, ACTIONS})
FIRST_DAY = date(2016, 1, 1)
# The free plan refuses the last 15 minutes.
DELAY = timedelta(minutes=16)
# 200 requests a minute are allowed; this stays under it.
PER_SECOND = 3.0
_LIMIT = 40 * 1024 * 1024
TIMEFRAMES = {
    "1m": "1Min",
    "5m": "5Min",
    "15m": "15Min",
    "1h": "1Hour",
    "4h": "4Hour",
    "1d": "1Day",
}


@dataclass(frozen=True)
class Key:
    id: str = field(repr=False)
    secret: str = field(repr=False)

    def headers(self) -> dict[str, str]:
        return {"APCA-API-KEY-ID": self.id, "APCA-API-SECRET-KEY": self.secret}


# Keys Alpaca has refused since Studio started, so that they stop showing as connected.
REFUSED: set[Key] = set()


def symbol_of(listed: str) -> str:
    """Class shares are BRK-B in the list and BRK.B at Alpaca."""
    return listed.replace("-", ".")


def assets_file(data_root: Path) -> Path:
    return store.folder(data_root) / "lists" / "alpaca-assets.json"


def named(data_root: Path) -> dict[str, tuple[str, str]]:
    """Each symbol's name and exchange. Empty for a list saved without them."""
    try:
        found = json.loads(assets_file(data_root).read_text())
        return {str(s): (str(n), str(e)) for s, (n, e) in found.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def assets(data_root: Path) -> frozenset[str]:
    """The symbols Alpaca has, as last read. Empty before a key was saved."""
    try:
        return frozenset(json.loads(assets_file(data_root).read_text()))
    except (OSError, ValueError):
        return frozenset()


async def get(http: HttpClient, url: str, key: Key, params: Mapping[str, str]) -> tuple[bytes, Any]:
    if url not in _ALLOWED or urlsplit(url).scheme != "https":
        raise FinThesisError("That address is not one Studio may call.")
    try:
        response = await http.get(
            url, params=params, headers=key.headers(), max_response_bytes=_LIMIT
        )
    except httpx.HTTPStatusError as error:
        # What Alpaca wrote back is not repeated.
        status = error.response.status_code
        if status == 401 or (status == 403 and url == ASSETS):
            REFUSED.add(key)
            message = "Alpaca did not accept the key. Use a paper-trading key and check both parts."
        elif status == 403:
            message = "Your Alpaca account does not allow the full-market feed for these dates."
        elif status == 429:
            message = "Alpaca says there were too many requests. Try again in a minute."
        else:
            message = f"Alpaca answered with HTTP {status}."
        raise FinThesisError(message) from None
    except httpx.HTTPError:
        raise FinThesisError("Alpaca could not be reached. Try again.") from None
    REFUSED.discard(key)
    try:
        return response.content, json.loads(response.content, parse_float=Decimal)
    except ValueError:
        raise FinThesisError("Alpaca's answer could not be read.") from None


async def fetch_assets(
    data_root: Path,
    key: Key,
    *,
    settings: HttpSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """Which US stocks and ETFs Alpaca has: each symbol with its name and exchange.
    The list stays on this computer."""
    async with open_configured_http_client(settings or HttpSettings(), transport=transport) as http:
        _, answer = await get(http, ASSETS, key, {"status": "active", "asset_class": "us_equity"})
    symbols = {
        str(one["symbol"]): [str(one.get("name") or ""), str(one.get("exchange") or "")]
        for one in map(obj, array(answer))
    }
    if not symbols:
        raise FinThesisError("Alpaca sent an empty list.")
    path = assets_file(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(symbols, sort_keys=True))
    os.replace(temporary, path)
    return len(symbols)
