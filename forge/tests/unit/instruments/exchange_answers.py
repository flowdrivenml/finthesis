"""Saved real answers served in place of the exchanges. Nothing here uses the network."""

import json
from collections.abc import Callable
from pathlib import Path

import httpx

from forge.instruments.refresh import ExchangeResult, refresh
from forge.shared.config.models import HttpSettings

SAMPLES = Path(__file__).parents[2] / "fixtures" / "instruments"
# 2026-12-27, when the samples were taken.
NOW = 1_798_400_000 * 1_000_000_000
# A test may replace one answer: a sample name to its new content or status.
type Change = Callable[[str], object]


def sample(name: str) -> str:
    return (SAMPLES / f"{name}.json").read_text()


def _name(request: httpx.Request) -> str:
    host, query = request.url.host, request.url.params
    if host == "api.bybit.com":
        if query.get("status") == "PreLaunch":
            return "bybit_prelaunch" if query["category"] == "linear" else "bybit_no_upcoming"
        return f"bybit_{query['category']}"
    raise AssertionError(f"No sample for {request.url}")


async def run(
    root: Path, *exchanges: str, change: Change | None = None, now: int = NOW
) -> dict[str, ExchangeResult]:
    def answer(request: httpx.Request) -> httpx.Response:
        name = _name(request)
        replaced = change(name) if change else None
        if isinstance(replaced, int):
            return httpx.Response(replaced, json={})
        if isinstance(replaced, str):
            return httpx.Response(200, content=replaced)
        if name == "bybit_no_upcoming":
            return httpx.Response(
                200,
                json={"retCode": 0, "result": {"category": "", "list": [], "nextPageCursor": ""}},
            )
        return httpx.Response(200, content=sample(name))

    results = await refresh(
        root,
        exchanges,
        settings=HttpSettings(max_attempts=1),
        pace=1000,
        transport=httpx.MockTransport(answer),
        clock=lambda: now,
    )
    return {result.exchange: result for result in results}


def edited(name: str, edit: Callable[[dict[str, object]], None]) -> str:
    """One sample with a change. Parsed loosely: only for tests of other fields."""
    value = json.loads(sample(name))
    edit(value)
    return json.dumps(value)
