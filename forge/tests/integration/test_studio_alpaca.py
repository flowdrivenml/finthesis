"""Alpaca with invented bars and an invented key. Nothing leaves this computer."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.datastore.formats import arrow
from forge.datastore.store import Store
from forge.instruments import alpaca
from forge.shared.config.models import AppSettings
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.terminal.console import create_console
from forge.startup.context import ApplicationContext
from forge.studio import alpaca as page

KEY, SECRET = "PKINVENTEDKEY0001", "inventedSecret000000000000000002"
NOW = datetime(2026, 3, 2, 12, 0, tzinfo=UTC)
SOURCE = Path(alpaca.__file__).read_text()


def bar(stamp: str) -> dict[str, object]:
    return {"t": stamp, "o": 10.5, "h": 11, "l": 10, "c": 10.25, "v": 1200, "n": 7, "vw": 10.4}


class Fake:
    """Answers like Alpaca, and remembers what was asked."""

    def __init__(self, status: int = 200) -> None:
        self.asked: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if request.headers["APCA-API-KEY-ID"] != KEY:
            return httpx.Response(401, json={"message": "no"})
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json=[{"symbol": "AAPL"}, {"symbol": "BRK.B"}])
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "subscription does not permit"})
        if "page_token" not in request.url.params:
            return httpx.Response(
                200,
                json={"bars": {"AAPL": [bar("2026-02-02T05:00:00Z")]}, "next_page_token": "more"},
            )
        return httpx.Response(
            200, json={"bars": {"AAPL": [bar("2026-02-03T05:00:00Z")]}, "next_page_token": None}
        )


class Memory:
    def __init__(self) -> None:
        self.value: str | None = None

    def load(self) -> str | None:
        return self.value

    def save(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ApplicationContext:
    monkeypatch.delenv("FINTHESIS_OFFLINE", raising=False)
    console = create_console()
    return ApplicationContext(
        AppSettings(), ProjectPaths(tmp_path, tmp_path / "data"), None, console, console
    )


def account(context: ApplicationContext, fake: Callable[..., httpx.Response], vault: Memory):
    return page.Alpaca(context, vault=lambda: vault, transport=httpx.MockTransport(fake))


def client(brokerage: page.Alpaca) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(page.router(brokerage))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://studio")


def nowhere_in(context: ApplicationContext) -> None:
    for path in context.paths.root.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert KEY.encode() not in content and SECRET.encode() not in content, path


@pytest.mark.anyio
async def test_key_is_checked_kept_and_never_shown(
    context: ApplicationContext, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake, vault = Fake(), Memory()
    brokerage = account(context, fake, vault)
    async with client(brokerage) as api:
        first = await api.get("/alpaca")
        assert not first.json()["connected"] and not fake.asked

        wrong = await api.post("/alpaca/key", json={"key": "PKWRONGWRONG", "secret": SECRET})
        assert wrong.status_code == 409 and vault.value is None and SECRET not in wrong.text
        odd = await api.post("/alpaca/key", json={"key": KEY, "secret": "a\nb"})
        assert odd.status_code == 409 and KEY not in odd.text

        saved = await api.post("/alpaca/key", json={"key": KEY, "secret": SECRET})
        assert saved.json()["connected"] and saved.json()["symbols"] == 2
        assert KEY not in saved.text and SECRET not in saved.text
        assert alpaca.assets(context.paths.data_root) == {"AAPL", "BRK.B"}
        assert alpaca.symbol_of("BRK-B") == "BRK.B"
        nowhere_in(context)

        gone = await api.post("/alpaca/key/remove", json={})
        assert not gone.json()["connected"] and vault.value is None
        assert not alpaca.assets_file(context.paths.data_root).exists()
    assert KEY not in caplog.text and SECRET not in caplog.text
    assert {request.url.host for request in fake.asked} == {"paper-api.alpaca.markets"}


@pytest.mark.anyio
async def test_only_two_addresses_and_only_reading(context: ApplicationContext) -> None:
    fake = Fake()
    key = alpaca.Key(KEY, SECRET)
    assert KEY not in repr(key) and SECRET not in repr(key)
    async with alpaca.open_configured_http_client(
        context.settings.http, transport=httpx.MockTransport(fake)
    ) as http:
        for address in (
            "https://paper-api.alpaca.markets/v2/orders",
            "https://paper-api.alpaca.markets/v2/positions",
            "https://api.alpaca.markets/v2/account",
        ):
            with pytest.raises(FinThesisError, match="not one Studio may call"):
                await alpaca._get(http, address, key, {})  # pyright: ignore[reportPrivateUsage]
    assert not fake.asked
    source = SOURCE
    assert all(word not in source for word in ("/orders", "/positions", "/account", ".post("))


@pytest.mark.anyio
async def test_bars_are_saved_as_bars_in_shares(context: ApplicationContext) -> None:
    fake = Fake()
    data = Store(context.paths, testing=True)
    wanted = alpaca.Wanted("AAPL", "1d", "split", date(2010, 1, 1), date(2026, 3, 2))
    rows = await alpaca.download(
        wanted,
        alpaca.Key(KEY, SECRET),
        context.paths.data_root / "alpaca" / "1",
        data,
        transport=httpx.MockTransport(fake),
        now=NOW,
    )
    assert rows == 2
    asked = fake.asked[0].url.params
    assert asked["start"] == "2016-01-01T00:00:00Z"
    assert asked["end"] == "2026-03-02T11:44:00Z"  # 16 minutes before now
    assert (asked["feed"], asked["adjustment"], asked["timeframe"]) == ("sip", "split", "1Day")
    assert fake.asked[1].url.params["page_token"] == "more"
    made = data.load("alpaca/aapl/bars-1d-split", "canonical")
    assert made.type == "bars" and made.source == "alpaca" and made.latest.made_from
    (file,) = made.latest.files
    table = arrow("parquet").read_table(data.location(made, file)).to_pydict()
    assert table["volume_unit"] == ["shares", "shares"]
    assert str(table["open"][0]).startswith("10.5")
    assert data.load("alpaca/aapl/bars-1d-split", "raw").latest.files[0].path.endswith(".gz")
    nowhere_in(context)


@pytest.mark.anyio
async def test_a_refused_feed_says_so_and_adds_nothing(context: ApplicationContext) -> None:
    fake = Fake(status=403)
    into = context.paths.data_root / "alpaca" / "1"
    wanted = alpaca.Wanted("AAPL", "1m", "raw", date(2026, 2, 1), date(2026, 2, 2))
    with pytest.raises(FinThesisError, match="does not allow the full-market feed"):
        await alpaca.download(
            wanted,
            alpaca.Key(KEY, SECRET),
            into,
            Store(context.paths, testing=True),
            transport=httpx.MockTransport(fake),
            now=NOW,
        )
    assert not into.exists()
    assert [request.url.params["feed"] for request in fake.asked] == ["sip"]


def test_a_download_runs_beside_studio_and_needs_a_listed_symbol(
    context: ApplicationContext,
) -> None:
    vault = Memory()
    vault.value = json.dumps([KEY, SECRET])
    brokerage = account(context, Fake(status=403), vault)
    body = page.AlpacaBars(symbol="AAPL", start=date(2026, 2, 1), end=date(2026, 2, 2))
    with pytest.raises(FinThesisError, match="no US stock"):
        brokerage.start(body)
    alpaca.assets_file(context.paths.data_root).parent.mkdir(parents=True)
    alpaca.assets_file(context.paths.data_root).write_text('["AAPL"]')
    brokerage.start(body)
    brokerage.wait()
    assert brokerage.job.state == "failed" and "full-market" in brokerage.job.message
    assert KEY not in brokerage.job.model_dump_json()
