"""Kalshi through Studio's routes and its notebook."""

import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import catalogue, notebook
from forge.getdata.more import kalshi
from forge.studio import more_sources
from forge.tests.unit.getdata.more_sources import context, no_keys, queue, run
from forge.tests.unit.getdata.test_kalshi import MARCH_2, MARKET, Kalshi, ready


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kalshi, "PACE", 1000.0)


@pytest.mark.anyio
async def test_no_route_asks_before_the_rule(tmp_path: Path) -> None:
    server = Kalshi()
    downloads = queue(context(tmp_path, httpx.MockTransport(server)))
    downloads.keys = no_keys()
    app = FastAPI()
    app.include_router(more_sources.router(None, downloads))  # pyright: ignore[reportArgumentType]
    find = {"data": "trades", "search": "rain"}
    body = {"data": "trades", "symbols": [MARKET.symbol], "first": "2026-03-02"}
    body["last"] = "2026-03-02"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        shown = (await client.get("/more/kalshi")).json()
        assert shown["accepted"] is None
        for path, sent in (("markets", find), ("queue", body), ("plan", body)):
            assert (await client.post(f"/more/kalshi/{path}", json=sent)).status_code == 409
        assert not server.asked
        version = shown["info"]["rules"]["version"]
        await client.post("/more/kalshi/rules", json={"version": version})
        assert not server.asked
        assert (await client.post("/more/kalshi/markets", json=find)).json()["total"] == 1
        server.asked.clear()
        assert (await client.post("/more/kalshi/plan", json=body)).status_code == 200
        assert not server.asked
        assert (await client.post("/more/kalshi/queue", json=body)).status_code == 200
        downloads.wait()
        assert downloads.jobs()[0].state == "done", downloads.jobs()[0].message
        taken = (await client.post("/more/kalshi/rules/withdraw")).json()
        assert taken["accepted"] is None
        server.asked.clear()
        assert (await client.post("/more/kalshi/queue", json=body)).status_code == 409
        assert not server.asked


def test_kalshi_is_offered_only_on_its_own() -> None:
    kinds = catalogue.load().kinds
    assert [k.id for k in kinds if any(s.id == "kalshi" for s in k.sources)] == ["kalshi"]
    (only,) = [k for k in kinds if k.id == "kalshi"]
    assert [s.id for s in only.sources] == ["kalshi"]


@pytest.mark.parametrize("data", ["bars-1h", "trades"])
def test_the_notebook_shows_the_rule_and_draws_the_price(tmp_path: Path, data: str) -> None:
    ctx = ready(tmp_path, Kalshi())
    done = run(ctx, MARKET, data, MARCH_2, MARCH_2)
    source = notebook.Source(
        MARKET, ctx.data.folder("raw", done.dataset), MARCH_2, date(2026, 3, 2), data
    )
    text = notebook.content("marimo", [source])
    assert "only for your own trading on Kalshi" in text and "fees" in text
    assert kalshi.AGREEMENT in text  # The address is whole.
    path = tmp_path / "book.py"
    variable = f"{data.replace('-', '_')}_1"
    path.write_text(
        text
        + "\nimport matplotlib\nmatplotlib.use('Agg')\n_, found = app.run()\n"
        + f"print(found['{variable}'].height, found['{variable}']['price'][0], "
        + "type(found['figure_1']).__name__)\n"
    )
    ran = subprocess.run([sys.executable, str(path)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    rows = "1" if data == "bars-1h" else "3"
    assert ran.stdout.split()[-3:] == [rows, "0.560000", "Figure"]
