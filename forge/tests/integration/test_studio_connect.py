"""The Connect page's routes, with invented keys and a pretend server."""

import base64
import json
import logging
import stat
import tomllib
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import openbb_keys
from forge.getdata.more import SOURCES, rules
from forge.getdata.more.keys import Keys
from forge.instruments import alpaca as instruments
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import open_configured_http_client
from forge.startup.context import ApplicationContext
from forge.studio import alpaca as account
from forge.studio import connect
from forge.tests.unit.getdata.more_sources import FAST, context, queue

ID, SECRET = "PKINVENTEDKEY0001", "inventedSecretInventedSecretInventedSecr0001"
KEYS = {
    "databento": "db-" + "invented" * 3 + "bento",
    "massive": "inventedMassiveKey000000000001",
    "cryptohftdata": "invented-cryptohft-key-0001",
    "fred": "inventedfred00000000000000000001",
    "eia": "inventedEia0000000000000000000000000001",
    "bls": "abcdef00000000000000000000000001",
    "cftc": "inventedCftcToken000000001",
    "congress": "inventedCongress000000000000000000001",
}


class Vault:
    def __init__(self) -> None:
        self.value: str | None = None

    def load(self) -> str | None:
        return self.value

    def save(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None


class Internet:
    """Answers for every source at once, and remembers what was asked."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.status = 200
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if self.down:
            raise httpx.ConnectError("offline", request=request)
        said = " ".join([str(request.url), *request.headers.values(), request.content.decode()])
        auth = request.headers.get("authorization", "")
        if auth.startswith("Basic "):
            said += base64.b64decode(auth[6:]).decode()
        right = any(key in said for key in [SECRET, *KEYS.values()])
        status = self.status if right else 401
        if request.url.host == "api.bls.gov":
            words = [] if right else [f"The key:{KEYS['bls']} provided by the User is invalid."]
            done = "REQUEST_SUCCEEDED" if right else "REQUEST_NOT_PROCESSED"
            return httpx.Response(self.status, json={"status": done, "message": words})
        if status != 200:
            return httpx.Response(status, json={"message": f"refused {said}"})
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json=[{"symbol": "AAPL"}])
        if request.url.path.endswith("jwt-token"):
            return httpx.Response(200, json={"jwt_token": "invented"})
        return httpx.Response(200, json={"results": [], "status": "OK"})


class Studio:
    def __init__(self, root: Path, *, store: bool = True) -> None:
        self.internet = Internet()
        transport = httpx.MockTransport(self.internet)
        ctx = context(root, transport)
        self.vaults: dict[str, Vault] = {}
        self.downloads = queue(ctx)
        self.downloads.keys = Keys(
            lambda source: self.vaults.setdefault(source, Vault()) if store else None
        )
        self.alpaca_vault = Vault()
        app_context = SimpleNamespace(
            paths=SimpleNamespace(data_root=ctx.data_root), settings=SimpleNamespace(http=FAST)
        )
        self.brokerage = account.Alpaca(
            cast("ApplicationContext", app_context),
            vault=lambda: self.alpaca_vault if store else None,
            transport=transport,
        )
        app = FastAPI()
        app.include_router(
            connect.router(
                connect.Connect(
                    self.downloads, self.brokerage, transport=transport, store=lambda: store
                )
            )
        )
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio"
        )
        self.answers: list[str] = []

    async def page(self) -> dict[str, dict[str, object]]:
        response = await self.client.get("/connect")
        self.answers.append(response.text)
        return {s["id"]: s for s in response.json()["sources"]}

    async def paste(self, source: str, text: str) -> httpx.Response:
        response = await self.client.post(f"/connect/{source}", json={"text": text})
        self.answers.append(response.text)
        return response

    async def rules(self, source: str) -> None:
        found = SOURCES[source].INFO.rules
        assert found
        rules.accept(self.downloads.data_root / "downloads", found, found.version)


@pytest.fixture(autouse=True)
def alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never the person's own OpenBB file."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("FINTHESIS_OFFLINE", raising=False)


def files_with_keys(root: Path) -> list[Path]:
    return [
        path
        for path in root.rglob("*")
        if path.is_file() and secrets_in(path.read_text(errors="replace"))
    ]


def secrets_in(text: str) -> list[str]:
    return [key for key in [ID, SECRET, *KEYS.values()] if key in text]


@pytest.mark.anyio
async def test_the_page_asks_nobody(tmp_path: Path) -> None:
    studio = Studio(tmp_path)
    async with studio.client:
        found = await studio.page()
    assert not studio.internet.asked
    assert list(found)[:4] == ["alpaca", "databento", "massive", "cryptohftdata"]
    assert "polymarket" not in found
    assert not any(s["connected"] for s in found.values())


@pytest.mark.anyio
@pytest.mark.parametrize("source", KEYS)
async def test_a_key_right_wrong_offline_and_removed(
    tmp_path: Path, source: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    studio = Studio(tmp_path)
    key = KEYS[source]
    async with studio.client:
        if source == "massive":
            # Nothing is asked of Massive before its rules.
            assert "rules" in (await studio.paste(source, key)).text
            assert not studio.internet.asked
            await studio.rules(source)
        for nonsense in ("", "hello there", "https://example.com/" + key, "x" * 900):
            assert (await studio.paste(source, nonsense)).status_code == 409
        assert not studio.internet.asked, "what is not a key is not sent"

        wrong = key[:-1] + ("2" if key[-1] != "2" else "3")
        refused = await studio.paste(source, wrong)
        assert refused.status_code == 409 and wrong not in refused.text, refused.text
        assert "did not accept" in refused.text
        studio.internet.down = True
        assert "could not be reached" in (await studio.paste(source, key)).text
        studio.internet.down, studio.internet.status = False, 429
        if source != "bls":
            assert "Too many" in (await studio.paste(source, key)).text
        studio.internet.status = 200
        assert not (await studio.page())[source]["connected"]

        accepted = await studio.paste(source, f"  API_KEY={key}\n")
        assert accepted.status_code == 200 and accepted.json()["connected"], accepted.text
        assert (await studio.page())[source]["connected"]
        removed = await studio.client.post(f"/connect/{source}/remove")
        assert removed.status_code == 200 and not removed.json()["connected"]
    assert not secrets_in("".join(studio.answers))
    assert not secrets_in(caplog.text)
    assert not files_with_keys(tmp_path)


@pytest.mark.anyio
async def test_both_alpaca_parts_in_any_order(tmp_path: Path) -> None:
    studio = Studio(tmp_path)
    async with studio.client:
        for first, second, missing in ((ID, SECRET, "secret key"), (SECRET, ID, "key ID")):
            half = await studio.paste("alpaca", first)
            assert half.status_code == 200 and not half.json()["connected"]
            assert missing in half.json()["part"]
            assert not studio.internet.asked, "half a key is not sent"
            assert (await studio.paste("alpaca", "something else")).status_code == 409
            assert (await studio.paste("alpaca", second)).json()["connected"]
            await studio.client.post("/connect/alpaca/remove")
            studio.internet.asked.clear()
        together = f"APCA_API_KEY_ID={ID}\nAPCA_API_SECRET_KEY={SECRET}\n"
        assert (await studio.paste("alpaca", together)).json()["connected"]
        assert len(studio.internet.asked) == 1
        assert studio.internet.asked[0].url.path == "/v2/assets"
        live = await studio.paste("alpaca", "AKINVENTEDLIVE00001")
        assert "live account" in live.text
        await studio.client.post("/connect/alpaca/remove")
        refused = await studio.paste("alpaca", f"{ID} {'wrong' * 8}")
        assert "confirm your email" in refused.text
    assert studio.alpaca_vault.value is None
    assert not secrets_in("".join(studio.answers))


@pytest.mark.anyio
async def test_without_a_password_store_nothing_is_written(tmp_path: Path) -> None:
    studio = Studio(tmp_path, store=False)
    async with studio.client:
        for source in ("databento", "cryptohftdata"):
            saved = await studio.paste(source, KEYS[source])
            assert saved.json()["connected"] and not saved.json()["kept"], saved.text
        assert (await studio.paste("alpaca", f"{ID} {SECRET}")).json()["kept"] is False
    assert not files_with_keys(tmp_path)


@pytest.mark.anyio
async def test_only_the_one_key_changes_in_openbbs_file(tmp_path: Path) -> None:
    path = openbb_keys.settings_file()
    assert path.is_relative_to(tmp_path)
    before = {
        "credentials": {"fmp_api_key": "theirs", "eia_api_key": None},
        "preferences": {"metadata": True},
        "something_new": [1, 2],
    }
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(before))
    path.chmod(0o640)
    studio = Studio(tmp_path)
    async with studio.client:
        assert (await studio.paste("fred", KEYS["fred"])).json()["connected"]
        after = json.loads(path.read_text())
        assert after["credentials"].pop("fred_api_key") == KEYS["fred"]
        assert after == before and stat.S_IMODE(path.stat().st_mode) == 0o640
        await studio.client.post("/connect/fred/remove")
        assert json.loads(path.read_text()) == before
        path.write_text("{ not json")
        refused = await studio.paste("fred", KEYS["fred"])
        assert refused.status_code == 409 and path.read_text() == "{ not json"
    assert not secrets_in("".join(studio.answers))


def test_the_links_are_dated_https_and_the_sources_own() -> None:
    listed = tomllib.loads(connect.FILE.read_text())
    assert isinstance(listed["checked"], date)
    for source in connect.facts()[1]:
        for url in (source.signup, source.keys, source.offer, source.limit):
            if not url:
                continue
            parts = urlsplit(url)
            host = parts.hostname or ""
            assert parts.scheme == "https", url
            assert host == source.domain or host.endswith("." + source.domain), url


def test_the_free_sources_are_counted_from_the_list() -> None:
    assert connect.free_crypto() == 8


@pytest.mark.anyio
async def test_a_saved_key_that_stops_working_is_no_longer_connected(tmp_path: Path) -> None:
    studio = Studio(tmp_path)
    async with studio.client:
        assert (await studio.paste("alpaca", f"{ID} {SECRET}")).json()["connected"]
        saved = studio.brokerage.key()
        assert saved
        # Alpaca refuses it later, such as after new keys were made there.
        studio.internet.status = 401
        async with open_configured_http_client(
            FAST, transport=httpx.MockTransport(studio.internet)
        ) as http:
            with pytest.raises(FinThesisError, match="did not accept"):
                await instruments.get(http, instruments.BARS, saved, {})
        found = (await studio.page())["alpaca"]
        assert not found["connected"] and found["refused"]
        assert "no longer accepts" in str(found["part"])
        assert studio.alpaca_vault.value, "nothing is removed by itself"
        studio.internet.status = 200
        assert (await studio.paste("alpaca", f"{ID} {SECRET}")).json()["connected"]
    assert not secrets_in("".join(studio.answers))
