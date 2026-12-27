"""The source list matches the downloader, and saved sidebars gain it once."""

import json
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from forge.historical.archives.sources.capabilities import source_capabilities
from forge.historical.archives.sources.exchanges import HISTORICAL_EXCHANGES
from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments.inventory import Package
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext, build_context
from forge.studio import data_sources, layout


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
        source.id: {item.type for item in source.data if item.status == "works"}
        for source in catalogue.sources
    }
    assert {key: value for key, value in listed.items() if value} == supported
    assert set(supported) == set(HISTORICAL_EXCHANGES)
    for source in catalogue.sources:
        assert all(item.type in catalogue.types for item in source.data)
        assert bool(source.tag) == (not listed[source.id])
    assert sum(len(group.sources) for group in catalogue.openbb) == 17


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
        assert [s["name"] for s in shown["sections"]] == ["My data", "Mine"]
        assert shown["sections"][0]["tools"] == ["data-sources", "markets", "datasets", "gone"]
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
    body = data_sources.OpenBBNotebook(
        project=UUID(project.id), name="openbb", environment=identity
    )
    with pytest.raises(FinThesisError, match="Install OpenBB"):
        data_sources.create(context, body)
    installed.append("openbb")
    assert data_sources.create(context, body) == "openbb.py"
    written = (project.directory / "notebooks/openbb.py").read_text()
    compile(written, "openbb.py", "exec")
    assert written.count("import ") == 2 and data_sources.IMPORT in written
    assert assigned == [(identity, "notebooks/openbb.py")]
    with pytest.raises(FinThesisError, match="already exists"):
        data_sources.create(context, body)
