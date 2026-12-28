"""Alpaca with invented bars and an invented key. Nothing leaves this computer."""

import json
import logging
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.datastore.formats import arrow
from forge.datastore.store import Store
from forge.getdata import alpaca as bars
from forge.getdata import engine, use
from forge.getdata.jobs import GetJob, GetPart, Queue
from forge.getdata.targets import DataTarget
from forge.instruments import alpaca
from forge.lab import projects
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context
from forge.studio import alpaca as page
from forge.studio import get_data

KEY, SECRET = "PKINVENTEDKEY0001", "inventedSecret000000000000000002"
NOW = datetime(2026, 3, 5, 12, 0, tzinfo=UTC)
AAPL = DataTarget(source="alpaca", type="stock", category="stock", symbol="AAPL", base="AAPL")
FAST = HttpSettings(requests_per_second=1000, max_attempts=2)


def bar(stamp: str) -> dict[str, object]:
    return {"t": stamp, "o": 10.5, "h": 11, "l": 10, "c": 10.25, "v": 1200, "n": 7, "vw": 10.4}


class Fake:
    """Answers like Alpaca: two bars a day, one to a page. Remembers what was asked."""

    def __init__(self, status: int = 200) -> None:
        self.asked: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if request.headers["APCA-API-KEY-ID"] != KEY:
            return httpx.Response(401, json={"message": f"bad key {KEY} {SECRET}"})
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json=[{"symbol": "AAPL"}, {"symbol": "BRK.B"}])
        if self.status != 200:
            headers = {"Retry-After": "0"} if self.status == 429 else {}
            headers |= {"Location": "https://example.com/elsewhere"} if self.status == 302 else {}
            return httpx.Response(self.status, headers=headers, json={"message": KEY})
        asked = request.url.params
        day, last = date.fromisoformat(asked["start"][:10]), date.fromisoformat(asked["end"][:10])
        stamps: list[str] = []
        while day <= last:
            if day.weekday() < 5:
                stamps += [f"{day}T14:30:00Z", f"{day}T14:31:00Z"]
            day += timedelta(days=1)
        at = int(asked.get("page_token", "0"))
        following = str(at + 2) if at + 2 < len(stamps) else None
        found = [bar(stamp) for stamp in stamps[at : at + 2]]
        return httpx.Response(200, json={"bars": {"AAPL": found}, "next_page_token": following})

    def bar_requests(self) -> list[httpx.QueryParams]:
        return [r.url.params for r in self.asked if r.url.path == "/v2/stocks/bars"]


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
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    (tmp_path / "engine").mkdir()
    return build_context(project_root=tmp_path, testing=True)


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


def store(context: ApplicationContext) -> Store:
    return Store(context.paths, testing=True)


async def fetch(
    context: ApplicationContext,
    fake: Fake,
    first: date,
    last: date,
    data: str = "bars-1m",
    *,
    key: alpaca.Key | None = None,
    now: datetime = NOW,
    keep: bool = True,
) -> engine.Progress:
    progress = engine.Progress()
    await bars.run(
        AAPL,
        data,
        first,
        last,
        store(context),
        context.paths.data_root,
        progress,
        key=key or alpaca.Key(KEY, SECRET),
        settings=FAST,
        transport=httpx.MockTransport(fake),
        now=now,
        keep=keep,
    )
    return progress


@pytest.mark.anyio
async def test_key_is_checked_kept_and_never_shown(
    context: ApplicationContext, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake, vault = Fake(), Memory()
    brokerage = account(context, fake, vault)
    stopped: list[bool] = []
    brokerage.removed = lambda: stopped.append(True)
    async with client(brokerage) as api:
        first = await api.get("/alpaca")
        assert not first.json()["connected"] and not fake.asked

        wrong = await api.post("/alpaca/key", json={"key": "PKWRONGWRONG", "secret": SECRET})
        assert wrong.status_code == 409 and vault.value is None
        assert "did not accept the key" in wrong.text
        assert SECRET not in wrong.text and KEY not in wrong.text
        odd = await api.post("/alpaca/key", json={"key": KEY, "secret": "a\nb"})
        assert odd.status_code == 409 and KEY not in odd.text

        saved = await api.post("/alpaca/key", json={"key": KEY, "secret": SECRET})
        assert saved.json()["connected"] and saved.json()["symbols"] == 2
        assert KEY not in saved.text and SECRET not in saved.text
        assert alpaca.assets(context.paths.data_root) == {"AAPL", "BRK.B"}
        assert alpaca.symbol_of("BRK-B") == "BRK.B"
        nowhere_in(context)

        gone = await api.post("/alpaca/key/remove", json={})
        assert not gone.json()["connected"] and vault.value is None and stopped
        assert brokerage.key() is None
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
            "https://data.alpaca.markets/v2/stocks/bars/../../../orders",
        ):
            with pytest.raises(FinThesisError, match="not one Studio may call"):
                await alpaca.get(http, address, key, {})
    assert not fake.asked
    for module in (alpaca, bars):
        source = Path(str(module.__file__)).read_text()  # noqa: ASYNC240
        assert all(word not in source for word in ("/orders", "/positions", "/account", ".post("))


@pytest.mark.anyio
async def test_the_key_does_not_follow_a_redirect(context: ApplicationContext) -> None:
    fake = Fake(status=302)
    with pytest.raises(FinThesisError, match="HTTP 302"):
        await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 2))
    assert [r.url.host for r in fake.asked] == ["data.alpaca.markets"]


@pytest.mark.anyio
async def test_every_page_is_kept_as_sent_and_only_missing_days_are_asked(
    context: ApplicationContext,
) -> None:
    fake = Fake()
    progress = await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 3))
    assert progress.message == "4 bars."
    assert [p.get("page_token") for p in fake.bar_requests()] == [None, "2"]
    assert {p["feed"] for p in fake.bar_requests()} == {"sip"}

    data = store(context)
    raw = data.load("alpaca/stock/aapl/bars-1m", "raw")
    sent = [fake(request).content for request in fake.asked[:2]]
    assert [data.location(raw, f).read_bytes() for f in raw.latest.files] == sent
    made = data.load("alpaca/stock/aapl/bars-1m", "canonical")
    (file,) = made.latest.files
    table = arrow("parquet").read_table(data.location(made, file)).to_pydict()
    assert table["volume_unit"] == ["shares"] * 4

    fake.asked.clear()
    assert (await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 3))).message == (
        "You already have this."
    )
    assert not fake.asked
    await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 4))
    assert {p["start"] for p in fake.bar_requests()} == {"2026-03-04T00:00:00Z"}
    ignored = context.paths.data_root / "downloads/alpaca/.gitignore"
    assert ignored.read_text() == "*\n"
    nowhere_in(context)


@pytest.mark.anyio
async def test_the_last_fifteen_minutes_are_never_asked_for(
    context: ApplicationContext,
) -> None:
    fake = Fake()
    # Ten minutes after midnight, yesterday's last minutes are still too new.
    early = datetime(2026, 3, 5, 0, 10, tzinfo=UTC)
    await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 5), now=early)
    assert max(p["end"] for p in fake.bar_requests()) == "2026-03-03T23:59:59Z"
    with pytest.raises(FinThesisError, match="finished days"):
        await fetch(context, fake, date(2026, 3, 5), date(2026, 3, 5))


@pytest.mark.anyio
async def test_adjusted_prices_are_asked_whole_each_time(context: ApplicationContext) -> None:
    fake = Fake()
    data = "bars-1d-split-2026-03-02-2026-03-03"
    await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 3), data)
    fake.asked.clear()
    await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 3), data)
    assert {p["adjustment"] for p in fake.bar_requests()} == {"split"}
    assert len(fake.bar_requests()) == 2


@pytest.mark.anyio
async def test_the_request_limit_is_retried_then_said(context: ApplicationContext) -> None:
    fake = Fake(status=429)
    with pytest.raises(FinThesisError, match="too many requests") as refused:
        await fetch(context, fake, date(2026, 3, 2), date(2026, 3, 2))
    assert len(fake.asked) == 2 and KEY not in str(refused.value)
    assert not (store(context).folder("raw", "alpaca/stock/aapl/bars-1m") / "dataset.json").exists()


def job(project: str | None = None) -> GetJob:
    return GetJob(
        source="alpaca",
        parts=[GetPart(target=AAPL, kind="bars", data="bars-1m")],
        first=date(2026, 3, 2),
        last=date(2026, 3, 3),
        then="notebook" if project else "download",
        project=project,
    )


def queue(context: ApplicationContext, fake: Fake, key: Callable[[], alpaca.Key | None]) -> Queue:
    return Queue(
        context.paths.data_root,
        lambda: store(context),
        folder="downloads-testing",
        notebook=get_data.make_notebook(context, lambda: store(context)),
        used=get_data.note_use(context, lambda: store(context)),
        transport=httpx.MockTransport(fake),
        alpaca_key=key,
        settings=FAST,
    )


def test_a_wrong_or_removed_key_fails_and_says_why(
    context: ApplicationContext, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for key, said in (
        (alpaca.Key("PKWRONGWRONG", SECRET), "did not accept the key"),
        (None, "Add your Alpaca key"),
    ):
        downloads = queue(context, Fake(), lambda key=key: key)
        downloads.add(job())
        downloads.wait()
        done = downloads.jobs()[-1]
        assert done.state == "failed" and said in done.message
        assert SECRET not in done.model_dump_json()
    assert SECRET not in caplog.text and KEY not in caplog.text
    nowhere_in(context)


def test_notebook_outputs_git_and_deleting(context: ApplicationContext) -> None:
    project = projects.initialize(context.paths, "study")
    downloads = queue(context, Fake(), lambda: alpaca.Key(KEY, SECRET))
    downloads.add(job(project.id))
    downloads.wait()
    done = downloads.jobs()[-1]
    assert done.state == "done" and done.notebook.endswith(".py"), done.message
    notebook = project.directory / "notebooks" / done.notebook
    assert "Do not share or publish" in notebook.read_text()
    assert "notebooks/__marimo__/" in (project.directory / ".gitignore").read_text()

    # It runs, and reads the answers as they were sent.
    ran = subprocess.run([sys.executable, str(notebook)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr

    paths = context.paths
    none = get_data.saved_outputs(paths, project, "notebooks/" + done.notebook)
    assert not none.inside and not none.beside
    (notebook.parent / "__marimo__").mkdir()
    (notebook.parent / "__marimo__" / (notebook.stem + ".html")).write_text("10.25")
    assert get_data.saved_outputs(paths, project, done.notebook).beside

    cell: dict[str, object] = {
        "id": "a",
        "cell_type": "code",
        "metadata": {},
        "execution_count": 1,
        "source": "data('alpaca/stock/aapl/bars-1m')",
        "outputs": [{"output_type": "stream", "name": "stdout", "text": "10.25"}],
    }
    jupyter: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"widgets": 1},
        "cells": [cell],
    }
    (notebook.parent / "seen.ipynb").write_text(json.dumps(jupyter))
    assert get_data.saved_outputs(paths, project, "notebooks/seen.ipynb").inside
    clean = get_data.without_outputs(paths, project, "notebooks/seen.ipynb")
    text = (notebook.parent / clean).read_text()
    assert "10.25" not in text and "widgets" not in text
    assert "10.25" in (notebook.parent / "seen.ipynb").read_text()

    name = "alpaca/stock/aapl/bars-1m"
    data = store(context)
    (offered,) = use.offered(paths, data, project, set())
    assert offered.name == name
    # Keep on either copy keeps both.
    data.mark(name, "canonical", keep=True)
    assert use.offered(paths, data, project, set()) == []
    data.mark(name, "canonical", keep=False)
    assert get_data.ProjectData(context, downloads, lambda: False).delete([offered]).startswith("1")
    left = [
        p
        for p in (paths.data_root / "downloads-testing").rglob("*")
        if p.suffix in (".json", ".parquet") and ".adding" not in p.parts and p.name != "queue.json"
    ]
    assert left == []
    nowhere_in(context)


def test_the_instrument_search_offers_us_shares(context: ApplicationContext) -> None:
    from forge.instruments import markets

    listed = markets.Saved(context.paths.data_root)
    assert get_data.stocks(listed, "AAPL", []) == []
    # With a key, a symbol Alpaca has can be typed without any saved list.
    alpaca.assets_file(context.paths.data_root).parent.mkdir(parents=True, exist_ok=True)
    alpaca.assets_file(context.paths.data_root).write_text('["AAPL", "BRK.B"]')
    (found,) = get_data.stocks(listed, "brk-b", [])
    assert found.id == "stock|BRK.B" and found.targets["alpaca"].symbol == "BRK.B"
    (again,) = get_data.stocks(listed, "", ["stock|AAPL"])
    assert again.label.startswith("AAPL")
