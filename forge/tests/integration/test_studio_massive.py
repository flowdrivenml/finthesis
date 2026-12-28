"""Massive through Studio's routes, its notebook and a shared project's warnings."""

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import notebook
from forge.getdata.jobs import Queue
from forge.getdata.more import massive
from forge.lab.projects import bundles
from forge.shared.errors import FinThesisError
from forge.studio import get_data, more_sources
from forge.tests.unit.getdata.more_sources import context, job, no_keys, queue, run
from forge.tests.unit.getdata.test_massive import KEY, MARCH_2, STOCK, Massive, everywhere, ready


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(massive, "PACE", 1000.0)


def studio(root: Path, server: Massive) -> tuple[httpx.AsyncClient, Queue]:
    downloads = queue(context(root, httpx.MockTransport(server)))
    downloads.keys = no_keys()
    app = FastAPI()
    app.include_router(more_sources.router(None, downloads))  # pyright: ignore[reportArgumentType]
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, downloads


FIND = {"data": "bars-1d", "search": "fruit"}
BODY = {"data": "bars-1d", "symbols": ["AAPL"], "first": "2026-03-02", "last": "2026-03-02"}


@pytest.mark.anyio
async def test_no_route_asks_before_the_rules_and_the_key_stays_out(tmp_path: Path) -> None:
    server = Massive()
    client, downloads = studio(tmp_path, server)
    answers: list[str] = []
    async with client:

        async def post(path: str, body: object = None) -> httpx.Response:
            response = await client.post("/more/massive" + path, json=body)
            answers.append(response.text)
            return response

        shown = (await client.get("/more/massive")).json()
        assert shown["accepted"] is None and len(shown["info"]["rules"]["lines"]) == 4
        for path, body in (("/key", {"key": KEY}), ("/markets", FIND), ("/queue", BODY)):
            assert (await post(path, body)).status_code == 409, path
        assert not server.requests
        version = shown["info"]["rules"]["version"]
        assert (await post("/rules", {"version": "old"})).status_code == 409
        assert (await post("/rules", {"version": version})).json()["accepted"]
        assert not server.requests
        refused = await post("/key", {"key": "wrong-invented-key"})
        assert refused.status_code == 409 and "wrong-invented-key" not in refused.text
        assert (await post("/key", {"key": KEY})).json()["connected"]
        found = (await post("/markets", FIND)).json()
        assert found["found"][0]["label"] == "AAPL, Invented Fruit Inc."
        server.requests.clear()
        assert (await post("/plan", BODY)).json()["files"] == 1
        assert not server.requests
        assert (await post("/queue", BODY)).status_code == 200
        downloads.wait()
        assert downloads.jobs()[0].state == "done", downloads.jobs()[0].message
        listed = (await client.get("/more/massive/everything")).json()
        assert listed["datasets"] == ["massive/aapl/bars-1d"]
        assert not (await post("/key/remove")).json()["connected"]
        # Removing the key deletes nothing.
        assert (await client.get("/more/massive/everything")).json()["datasets"]
        server.requests.clear()
        assert "Save your Massive key" in (await post("/queue", BODY)).text
        assert not server.requests
        assert (await post("/everything/delete")).status_code == 200
        assert not (await client.get("/more/massive/everything")).json()["datasets"]
    assert not any(KEY in answer for answer in answers)
    assert KEY.encode() not in everywhere(tmp_path)


def test_nothing_is_deleted_while_downloading(tmp_path: Path) -> None:
    server = Massive()
    downloads = queue(context(tmp_path, httpx.MockTransport(server)))
    waiting = job(STOCK, "bars-1d", MARCH_2, MARCH_2)
    downloads._load().append(waiting)  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(Exception, match="Wait for the download"), downloads.idle("massive"):
        pass


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_the_notebook_shows_the_rules_and_reads_the_bars(tmp_path: Path, editor: str) -> None:
    server = Massive()
    ctx = ready(tmp_path, server)
    for data in ("bars-1d", "trades"):
        done = run(ctx, STOCK, data, MARCH_2, date(2026, 3, 3))
        source = notebook.Source(
            STOCK, ctx.data.folder("raw", done.dataset), MARCH_2, date(2026, 3, 3), data
        )
        text = notebook.content(editor, [source])  # pyright: ignore[reportArgumentType]
        assert "No training of machine learning models" in text
        assert KEY not in text
        assert get_data._PRIVATE["Massive"].search(text)  # pyright: ignore[reportPrivateUsage]
        if editor == "jupyter":
            cells = json.loads(text)["cells"]
            code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
        else:
            code = text + "\napp.run()\n"
        path = tmp_path / f"book_{data}.py"
        path.write_text(code)
        ran = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
        assert ran.returncode == 0, ran.stderr


def test_a_night_trade_belongs_to_the_next_trading_day(tmp_path: Path) -> None:
    ctx = ready(tmp_path, Massive(), today=date(2026, 12, 20))
    day = date(2026, 12, 8)
    done = run(ctx, STOCK, "bars-1h", day, day)
    source = notebook.Source(STOCK, ctx.data.folder("raw", done.dataset), day, day, "bars-1h")
    path = tmp_path / "book.py"
    path.write_text(
        notebook.content("marimo", [source])
        + "\n_, found = app.run()\n"
        + "row = found['bars_1h_1'].row(0, named=True)\n"
        + "print(row['time'].day, row['time'].hour, row['trading_day'])\n"
    )
    ran = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
    assert ran.stdout.split() == ["7", "21", "2026-12-08"], ran.stderr


def test_a_shared_project_cannot_hold_the_answers(tmp_path: Path) -> None:
    """A bundle takes only chosen notebooks, helpers, example config and a README."""
    ctx = ready(tmp_path, Massive())
    done = run(ctx, STOCK, "bars-1d", MARCH_2, MARCH_2)
    (file,) = [f for f in ctx.data.load(done.dataset, "raw").latest.files]
    data = ctx.data.location(ctx.data.load(done.dataset, "raw"), file)
    with pytest.raises(FinThesisError, match="Unsupported project file"):
        bundles.create(ctx.data.paths, "shared", data.parent, [data.name])
