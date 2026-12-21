"""Managed notebook defaults must never resolve an overlapping ID in another registry."""

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from forge.datasets import MarketData
from forge.lab import RegisteredSource, Research, StreamRequest, projects
from forge.shared.database import connection as db
from forge.shared.database.migrations import migrate_database
from forge.shared.paths import ProjectPaths
from forge.tests.integration.inspection_fixture import starter

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.mark.asyncio
async def test_managed_testing_registry(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("polars")
    paths = ProjectPaths.resolve(root=workspace)
    project = projects.initialize(paths, "liquidity")
    projects.initialize(paths, "other")
    await asyncio.to_thread(migrate_database, testing=False, project_root=workspace)
    with db.database_environment(testing=False):
        production = await db.selected_registry_id(workspace)
        assert await starter(paths) == 1
    testing = await db.selected_registry_id(workspace)
    assert await starter(paths) == 1
    assert production != testing

    standalone = Research.open(project.id, root=workspace).market
    default = await standalone.open_registered(publication_id=1)
    assert default.registry_context == "production:" + production
    assert (await standalone.find_registered())["environment"] == "production"
    selected = await standalone.open_registered(publication_id=1, testing=True)
    assert selected.registry_context == "testing:" + testing
    assert selected.path != default.path

    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    monkeypatch.setenv("FINTHESIS_RESEARCH_PROJECT", project.id)
    monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", "testing:" + testing)
    monkeypatch.setenv("FINTHESIS_RESEARCH_DATA_ROOT", str(paths.data_root))
    research = Research.open(project.id)
    with pytest.raises(ValueError, match="original research project"):
        Research.open("other")
    with pytest.raises(ValueError, match="storage settings changed"):
        Research.open(project.id, root=workspace, data_root=workspace / "other")
    with db.database_environment(testing=False):
        for market in (research.market, MarketData()):
            assert (await market.find_registered())["environment"] == "testing"
            assert (await market.open_registered(publication_id=1)).path == selected.path
            assert (
                await market.open_registered(file_id=1)
            ).registry_context == "testing:" + testing
            with pytest.raises(ValueError, match="environment"):
                await market.find_registered(testing=False)
            with pytest.raises(ValueError, match="environment"):
                await market.open_registered(publication_id=1, testing=False)
        async with db.database_connection(db.database_dsn(workspace)) as connection:
            with pytest.raises(db.DatabaseError, match="purpose testing"):
                await research.register_result(connection, uuid4(), digest="a" * 64)
        assert db.database_purpose() == "production"
    request = StreamRequest(stream_id="binance.linear.perpetual.ETHUSDT.trades", kind="trades")
    for source in (
        RegisteredSource(registry=UUID(production), environment="production", publication_id=1),
        RegisteredSource(registry=uuid4(), environment="testing", publication_id=1),
    ):
        with pytest.raises(ValueError, match="reviewed registry"):
            await research.select_registered(source, request)

    # Replace the testing registry with a fresh one containing the same numeric ID.
    def replacement_directory(_root: Path | None) -> Path:
        return workspace / "replacement"

    monkeypatch.setattr(db, "registry_directory", replacement_directory)
    await asyncio.to_thread(migrate_database, testing=True, project_root=workspace)
    assert await starter(paths) == 1
    with pytest.raises(db.DatabaseError, match="original verified database identity"):
        await research.market.find_registered()
    with pytest.raises(db.DatabaseError, match="original verified database identity"):
        await research.market.open_registered(publication_id=1)
    async with db.database_connection(db.database_dsn(workspace)) as connection:
        with pytest.raises(ValueError, match="another research registry"):
            await research.register_result(connection, uuid4(), digest="a" * 64)

    handle = research.market
    monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", "production:" + production)
    with pytest.raises(ValueError, match="registry changed"):
        await handle.find_registered()
    with pytest.raises(ValueError, match="registry changed"):
        await research.market.open_registered(file_id=1)


@pytest.mark.parametrize("value", ["", "unknown:0", "production:invalid", None])
def test_bad_launch_context(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv("FINTHESIS_RESEARCH_PROJECT", str(uuid4()))
    if value is not None:
        monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", value)
    else:
        monkeypatch.delenv("FINTHESIS_RESEARCH_REGISTRY", raising=False)
    with pytest.raises(ValueError, match="Invalid managed research registry"):
        MarketData(root=workspace)
