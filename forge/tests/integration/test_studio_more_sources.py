"""The routes of the sources with their own page. Invented answers only."""

from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import catalogue, more
from forge.getdata.jobs import Queue
from forge.getdata.more import cryptohftdata
from forge.studio import more_sources
from forge.tests.unit.getdata.more_sources import context, no_keys, queue
from forge.tests.unit.getdata.test_cryptohftdata import Source


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cryptohftdata, "PACE", {"anonymous": 1000.0, "keyed": 1000.0})


def studio(root: Path, source: Source) -> tuple[httpx.AsyncClient, Queue]:
    downloads = queue(context(root, httpx.MockTransport(source)))
    downloads.keys = no_keys()
    app = FastAPI()
    app.include_router(more_sources.router(None, downloads))  # pyright: ignore[reportArgumentType]
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, downloads


BODY = {
    "venue": "bybit",
    "data": "liquidations",
    "symbols": ["BTCUSDT"],
    "first": "2026-03-02",
    "last": "2026-03-02",
}


@pytest.mark.anyio
async def test_nothing_is_asked_until_a_button(tmp_path: Path) -> None:
    source = Source()
    client, downloads = studio(tmp_path, source)
    async with client:
        shown = (await client.get("/more/cryptohftdata")).json()
        assert shown["info"]["name"] == "CryptoHFTData" and not shown["connected"]
        list_ = "/more/cryptohftdata/markets?venue=bybit&data=liquidations"
        assert (await client.get(list_)).json() == {"read": None, "total": 0, "found": []}
        assert not source.headers
        # A symbol that is not in the source's list is never asked for.
        refused = await client.post("/more/cryptohftdata/plan", json=BODY)
        assert refused.status_code == 409 and "not in the source's list" in refused.text
        assert not source.headers
        read = await client.post(
            "/more/cryptohftdata/markets", json={"venue": "bybit", "data": "liquidations"}
        )
        assert read.json()["total"] == 2
        assert (await client.get(list_ + "&search=btc")).json()["found"][0]["symbol"] == "BTCUSDT"
        source.headers.clear()
        plan = (await client.post("/more/cryptohftdata/plan", json=BODY)).json()
        assert (plan["files"], plan["bytes"], plan["seconds"]) == (24, None, 24)
        assert not source.headers  # The plan of hour files needs no request.
        started = await client.post("/more/cryptohftdata/queue", json=BODY)
        assert started.status_code == 200, started.text
        downloads.wait()
        assert downloads.jobs()[0].state == "done"


@pytest.mark.anyio
async def test_a_key_is_saved_only_once_accepted(tmp_path: Path) -> None:
    client, downloads = studio(tmp_path, Source())
    async with client:
        refused = await client.post("/more/cryptohftdata/key", json={"key": "wrong-key-x"})
        assert refused.status_code == 409 and "wrong-key-x" not in refused.text
        assert downloads.keys.get("cryptohftdata") is None
        saved = (await client.post("/more/cryptohftdata/key", json={"key": "invented-key"})).json()
        # With no password store it is forgotten when Studio closes.
        assert saved["connected"] and not saved["kept"] and "invented-key" not in str(saved)
        removed = (await client.post("/more/cryptohftdata/key/remove")).json()
        assert not removed["connected"]
    assert not any(
        b"invented-key" in path.read_bytes()
        for path in tmp_path.rglob("*")  # noqa: ASYNC240
        if path.is_file()
    )


def test_a_source_that_costs_money_is_never_called_free() -> None:
    offers = [(kind.id, s) for kind in catalogue.load().kinds for s in kind.sources if s.page]
    for kind, offer in offers:
        info = more.SOURCES[offer.id].INFO
        paid = bool(info.cost) or kind in info.paid_data
        assert (offer.price != "Free") == paid, offer.id
