"""The source list matches the downloader, and saved sidebars gain it once."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from forge.getdata import more
from forge.historical.archives.sources.capabilities import source_capabilities
from forge.historical.archives.sources.exchanges import HISTORICAL_EXCHANGES
from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments import selection
from forge.lab.environments.inventory import Package
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context
from forge.studio import data_sources, layout


@pytest.mark.usefixtures("deribit_on")
def test_works_means_the_downloader_accepts_it() -> None:
    supported: dict[str, set[str]] = {}
    for row in source_capabilities():
        name = {"trades": "trades", "order_book_l2": "order_book"}[row.data_type]
        if row.instrument_type == "option":
            if name != "trades":
                continue  # Option order books are listed under order books.
            name = "option_trades"
        supported.setdefault(row.exchange, set()).add(name)
    catalogue = data_sources.catalogue()
    listed = {
        source.id: {item.type for item in source.data if item.status == "works" and not item.via}
        for source in catalogue.sources
    }
    # What finthesis-adapters downloads, not the historical downloader.
    adapted = [
        (source.id, item.type, item.status)
        for source in catalogue.sources
        for item in source.data
        if item.via == "adapter"
    ]
    assert [(source, data) for source, data, status in adapted if status == "works"] == [
        ("binance", "bars"),
        ("bybit", "bars"),
        ("bybit", "mark_index"),
        ("bybit", "funding"),
        ("bybit", "open_interest"),
        ("bybit", "long_short_ratio"),
        ("bybit", "option_volatility"),
        ("okx", "order_book_400"),
        ("okx", "bars"),
        ("okx", "funding"),
    ]
    # Sources with their own Get data page: exactly what is built.
    pages = {
        source.id: {item.type for item in source.data if item.via == "get-data"}
        for source in catalogue.sources
    }
    assert {key: value for key, value in pages.items() if value} == {
        "cryptohftdata": {"trades", "order_book", "funding", "open_interest", "liquidations"},
        "lighter": {"trades", "open_interest", "mark_prices"},
        "kraken": {"trades"},
        "hyperliquid": {"trades", "snapshots", "funding", "open_interest"},
        "massive": {"trades", "bars"},
        "kalshi": {"trades", "bars"},
        "databento": {"trades", "order_book", "order_book_l3", "bars"},
        "deribit": {"option_trades", "trades", "bars", "funding"},
    }
    assert all(
        item.status == "works"
        for source in catalogue.sources
        for item in source.data
        if item.via == "get-data"
    )
    assert set(more.SOURCES) == {key for key, value in pages.items() if value}
    assert {key: value for key, value in listed.items() if value} == supported
    assert set(supported) == set(HISTORICAL_EXCHANGES)
    for source in catalogue.sources:
        assert all(item.type in catalogue.types for item in source.data)
        assert bool(source.tag) == (not listed[source.id] and not pages[source.id])
    assert sum(len(group.sources) for group in catalogue.openbb) == 17
    # CCXT's own names; "gate" is its name for Gate.io.
    assert {s.id: s.ccxt.id for s in catalogue.sources if s.ccxt} == {
        **{
            name: name
            for name in ("binance bybit okx bitget deribit kraken lighter hyperliquid".split())
        },
        "gateio": "gate",
    }


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ApplicationContext:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    return build_context(project_root=root, testing=True)


def saved(context: ApplicationContext) -> Path:
    return layout.shared_directory(context) / "layout.json"


@pytest.mark.anyio
async def test_a_saved_sidebar_gains_data_sources_once(context: ApplicationContext) -> None:
    before = json.dumps(
        {
            "revision": 4,
            "sections": [
                {"id": "data", "name": "My data", "tools": ["markets", "datasets", "gone"]},
                {"id": "section-1", "name": "Mine", "tools": ["home"]},
            ],
        }
    )
    saved(context).write_text(before)
    app = FastAPI()
    app.include_router(layout.router(context, None))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        shown = (await client.get("/layout")).json()
        # Study, which has a place of its own, comes in a section of its own.
        assert [s["name"] for s in shown["sections"]] == ["My data", "Mine", "Research"]
        # My data and Instruments, added later, come right after it.
        offered = ["data-sources", "my-data", "instruments", "markets", "datasets", "gone"]
        assert shown["sections"][0]["tools"] == offered
        # Reading changes nothing on disk.
        assert saved(context).read_text() == before
        # Pinning keeps the saved sidebar as it was.
        pin = {"kind": "project", "key": "p", "label": "P"}
        await client.post("/layout/pins", json={"pin": pin, "action": "pin"})
        assert "data-sources" not in saved(context).read_text()

        removed = shown["sections"]
        removed[0]["tools"].remove("data-sources")
        after = (
            await client.post("/layout/sections", json={"revision": 4, "sections": removed})
        ).json()
        assert "data-sources" not in after["sections"][0]["tools"]
        assert "data-sources" not in (await client.get("/layout")).text
    # An older Studio reads the file too: it holds no new fields.
    layout.Layout.model_validate_json(saved(context).read_bytes())


def test_instruments_follows_data_sources_wherever_it_was_put() -> None:
    saved = layout.Layout(
        sections=[
            layout.SidebarSection(id="data", name="Data", tools=["datasets"]),
            layout.SidebarSection(id="mine", name="Mine", tools=["home", "data-sources", "news"]),
        ]
    )
    shown = layout.offer(saved, {"data-sources", "study", "practice"}).sections
    assert shown is not None
    assert [s.tools for s in shown] == [
        ["datasets"],
        ["home", "data-sources", "my-data", "instruments", "news"],
    ]
    # Offered once: afterwards the saved sidebar is left as the user made it.
    offered = {"data-sources", "my-data", "instruments", "study", "practice"}
    assert layout.offer(saved, offered) == saved
    # Who already had Instruments gets My data alone, once.
    later = layout.offer(saved, offered - {"my-data"}).sections
    assert later is not None
    assert later[1].tools == ["home", "data-sources", "my-data", "news"]


def test_openbb_notebook_uses_the_chosen_environment(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    projects.initialize(context.paths, "study")
    project = projects.resolve(context.paths, "study")
    installed: list[str] = []
    assigned: list[tuple[str, str | None]] = []

    def details(_: object, environment: str) -> env.EnvironmentDetails:
        packages = [Package(name=name, version="5.0.0", direct=True) for name in installed]
        return env.EnvironmentDetails(packages=packages, notebooks=[], lock=None, problem=None)

    def assign(_: object, __: object, environment: str, notebook: str | None = None) -> None:
        assigned.append((environment, notebook))

    monkeypatch.setattr(data_sources.env, "details", details)
    monkeypatch.setattr(data_sources.env, "assign", assign)
    identity = str(uuid4())
    body = data_sources.LibraryNotebook(
        project=UUID(project.id), name="openbb", environment=identity
    )
    with pytest.raises(FinThesisError, match="Install OpenBB"):
        data_sources.create(context, "openbb", body)
    installed.append("openbb")
    assert data_sources.create(context, "openbb", body) == "openbb.py"
    written = (project.directory / "notebooks/openbb.py").read_text()
    compile(written, "openbb.py", "exec")
    assert written.count("import ") == 2 and data_sources.IMPORT in written
    assert assigned == [(identity, "openbb.py")]
    with pytest.raises(FinThesisError, match="already exists"):
        data_sources.create(context, "openbb", body)


def test_ccxt_notebook_uses_the_chosen_exchange(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    projects.initialize(context.paths, "study")
    project = projects.resolve(context.paths, "study")
    package = tmp_path / "env/lib/python3.13/site-packages/ccxt"
    package.mkdir(parents=True)
    # Read, never run: importing this file would fail.
    (package / "__init__.py").write_text("raise SystemExit\nexchanges = ['gate', 'zaif']\n")

    @contextmanager
    def lease(_: object, __: str) -> Generator[tuple[Path, None]]:
        yield tmp_path / "env/bin/python", None

    def details(_: object, __: str) -> env.EnvironmentDetails:
        return env.EnvironmentDetails(
            packages=[Package(name="ccxt", version="4.5.99", direct=True)],
            notebooks=[],
            lock=None,
            problem=None,
        )

    monkeypatch.setattr(data_sources.env, "lease", lease)
    monkeypatch.setattr(data_sources.env, "details", details)
    monkeypatch.setattr(selection, "lease", lease)
    assert data_sources.ccxt_exchanges(context.paths, "x") == ["gate", "zaif"]

    def notebook(name: str, exchange: str, editor: str = "marimo") -> str:
        body = data_sources.LibraryNotebook.model_validate(
            {
                "project": project.id,
                "name": name,
                "environment": str(uuid4()),
                "exchange": exchange,
                "editor": editor,
            }
        )
        made = data_sources.create(context, "ccxt", body)
        return (project.directory / "notebooks" / made).read_text()

    gate = notebook("gate", "gate")
    compile(gate, "gate.py", "exec")
    assert selection.associations(project).notebooks["gate.py"]
    assert 'ccxt.gate({"enableRateLimit": True})' in gate
    assert "exchange.number = str" in gate and '"BTC/USDT"' in gate
    assert "ccxt.zaif(" in notebook("zaif", "zaif")
    cell = json.loads(notebook("upbit", "upbit", "jupyter"))["cells"][0]
    compile(cell["source"], "upbit", "exec")
    assert '"BTC/KRW"' in cell["source"]
    with pytest.raises(FinThesisError, match="does not list"):
        notebook("other", "nothere")
