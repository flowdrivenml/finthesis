"""One free request that says whether a key works.

The request goes straight to the transport: nothing logs its address or headers,
and no redirect is followed. A source's own words are never shown, because some
repeat the key in them.
"""

from __future__ import annotations

import base64
import json

import httpx

from forge.shared.errors import FinThesisError
from forge.shared.http.configured import offline

_TIMEOUT = {"connect": 20.0, "read": 30.0, "write": 30.0, "pool": 20.0}


def _request(source: str, key: str) -> httpx.Request:
    basic = base64.b64encode(f"{key}:".encode()).decode()
    method, url, headers, body = {
        "massive": (
            "GET",
            "https://api.massive.com/v3/reference/tickers?market=stocks&limit=1",
            {"Authorization": f"Bearer {key}"},
            None,
        ),
        "cryptohftdata": (
            "POST",
            "https://api.cryptohftdata.com/v1/jwt-token",
            {"X-API-Key": key},
            None,
        ),
        "databento": (
            "GET",
            "https://hist.databento.com/v0/metadata.list_datasets",
            {"Authorization": f"Basic {basic}"},
            None,
        ),
        "fred": (
            "GET",
            "https://api.stlouisfed.org/fred/v2/release/observations?release_id=10&format=json&limit=1",
            {"Authorization": f"Bearer {key}"},
            None,
        ),
        # EIA reads its key only from the address. It goes over HTTPS to EIA alone.
        "eia": ("GET", f"https://api.eia.gov/v2/?api_key={key}", {}, None),
        "bls": (
            "POST",
            "https://api.bls.gov/publicAPI/v2/timeseries/data/",
            {"Content-Type": "application/json"},
            json.dumps({"seriesid": ["CUUR0000SA0"], "registrationkey": key}).encode(),
        ),
        "cftc": (
            "GET",
            "https://publicreporting.cftc.gov/resource/6dca-aqww.json?$limit=1",
            {"X-App-Token": key},
            None,
        ),
        "congress": (
            "GET",
            "https://api.congress.gov/v3/bill?limit=1&format=json",
            {"X-Api-Key": key},
            None,
        ),
    }[source]
    return httpx.Request(
        method,
        url,
        headers={"User-Agent": "FinThesis", "Accept": "application/json", **headers},
        content=body,
        extensions={"timeout": _TIMEOUT},
    )


def wrong(name: str) -> str:
    return f"{name} did not accept this key. Copy it again."


async def check(
    source: str, name: str, key: str, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    if offline():
        raise FinThesisError("Studio is offline. Unset FINTHESIS_OFFLINE=1 and retry.")
    request = _request(source, key)
    chosen = transport or httpx.AsyncHTTPTransport()
    try:
        response = await chosen.handle_async_request(request)
        try:
            content = await response.aread()
        finally:
            await response.aclose()
    except httpx.HTTPError:
        raise FinThesisError(f"No internet, or {name} could not be reached.") from None
    finally:
        if transport is None:
            await chosen.aclose()
    status = response.status_code
    if status == 429:
        raise FinThesisError(f"Too many requests to {name}. Wait a minute and try again.")
    if status == 402:
        raise FinThesisError(f"Your {name} plan does not include this.")
    if status in (400, 401, 403):
        raise FinThesisError(wrong(name))
    if status != 200:
        raise FinThesisError(f"{name} answered HTTP {status}. Try again later.")
    if source == "bls":
        _bls(name, content)


def _bls(name: str, content: bytes) -> None:
    """BLS answers 200 also when it refuses."""
    try:
        said = json.loads(content)
        done, words = said["status"], " ".join(said.get("message", []))
    except (ValueError, KeyError, TypeError):
        raise FinThesisError(f"{name}'s answer could not be read.") from None
    if done == "REQUEST_SUCCEEDED":
        return
    if "threshold" in words.lower():
        raise FinThesisError(f"Too many requests to {name}. Try again tomorrow.")
    raise FinThesisError(wrong(name))
