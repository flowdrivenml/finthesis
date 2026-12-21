"""The notebook API runs entirely in process, in isolated testing registries."""

import asyncio
import gzip
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from forge.catalog.models import Exchange, Instrument, Specification
from forge.historical.engine.managed import resolve
from forge.historical.imports.models import ImportIdentity
from forge.shared.database.connection import database_environment, pinned_registry
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.workflows import (
    ImportConfig,
    PipelineRecipe,
    Progress,
    RegistrationRecipe,
    WorkflowError,
    Workflows,
    recipe_python,
)

from .test_acquisition_execution import install_http

pytestmark = [pytest.mark.integration, pytest.mark.database]
ROOT = Path(__file__).resolve().parents[4]


def test_import_without_desktop_or_notebook_packages() -> None:
    check = """
import sys
for package in ('fastapi','uvicorn','textual','forge.studio','marimo','jupyterlab'):
    sys.modules[package]=None
from forge.workflows import Workflows
assert Workflows.open(testing=True).capabilities()
"""
    subprocess.run([sys.executable, "-c", check], cwd=ROOT, check=True)


@pytest.mark.asyncio
async def test_exact_source_and_programmatic_pipeline(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    ft = Workflows.open(testing=True)
    identity = await ft.registry_id()
    inputs = ft.pipeline().acquire(
        exchange="bybit",
        market="linear",
        instruments=["BTCUSDT", "ETHUSDT"],
        streams=["trades", "order_book_l2"],
        start="2026-10-27",
        end="2026-10-30",
    )
    multiple = inputs.include(
        exchange="binance", market="spot", instruments=["BTCUSDT"], streams=["trades"]
    )
    pipeline = multiple.normalize().merge(timeline_ordering="chronological")
    assert len(inputs.requests) == 4
    automatic = pipeline.convert(target="USD", max_staleness_ns=9007199254740993)
    assert "reference_stream_ids" not in automatic.to_toml()
    assert "9007199254740993" in automatic.to_toml()
    assert (
        pipeline.convert(target="USD", max_staleness_ns=1, reference_stream_ids=[])
        .to_toml()
        .count("reference_stream_ids")
        == 1
    )
    model = automatic.model
    assert isinstance(model, PipelineRecipe) and len(model.requests) == 5
    with pytest.raises(WorkflowError):
        inputs.include(
            exchange="bybit", market="linear", instruments=["BTCUSDT"], streams=["trades"]
        )
    with pytest.raises(WorkflowError, match="microsecond"):
        ft.parse("pipeline", pipeline.to_toml().replace("00:00:00", "00:00:00.123456789"))

    text = "# ''' and \"\"\" and a backslash \\\r\n" + automatic.to_toml()
    with pytest.raises(WorkflowError, match="private"):
        recipe_python(
            "pipeline",
            text + "# api_key = 'private'",
            name="tiny",
            testing=True,
            registry_id=identity,
        )
    exported = recipe_python("pipeline", text, name="tiny", testing=True, registry_id=identity)
    scope: dict[str, Any] = {}
    exec(exported, scope)
    reviewed = scope["recipe"]
    assert reviewed.to_toml() == text
    assert reviewed.model == automatic.model
    assert not (workspace / "data/runs").exists()
    assert not (workspace / "data/raw").exists()
    managed = ProjectPaths.resolve(root=workspace).pipeline_config_dir
    path = reviewed.export(managed / "tiny.toml")
    assert ft.recipes("pipeline") == ("tiny",)
    original = ft.load("pipeline", "tiny")
    assert (await original.plan()).report["recipe"] == (await reviewed.plan()).report["recipe"]
    assert ft.recipes("pipeline") == ("tiny",)
    await asyncio.to_thread(path.write_text, automatic.to_toml())
    with pytest.raises(WorkflowError, match="changed"):
        await original.validate()


@pytest.mark.asyncio
async def test_registry_and_managed_root_are_mandatory(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    identity = await ft.registry_id()
    with pinned_registry(str(uuid4())), pytest.raises(WorkflowError):
        await ft.registry_id()
    other = Workflows.open(project_root=workspace, testing=True, registry_id=str(uuid4()))
    with pytest.raises(WorkflowError, match="identity"):
        await other.datasets.find()
    monkeypatch.setenv("FINTHESIS_RESEARCH_REGISTRY", "testing:" + identity)
    with pytest.raises(WorkflowError, match="environment changed"):
        await ft.registry_id()
    with pytest.raises(WorkflowError, match="data root"):
        Workflows.open(project_root=workspace)
    monkeypatch.setenv("FINTHESIS_RESEARCH_DATA_ROOT", str(workspace / "data"))
    with pytest.raises(WorkflowError, match="original registry"):
        Workflows.open(project_root=workspace, testing=False)
    with database_environment(testing=False):
        notebook = Workflows.open(project_root=workspace)
        assert notebook.testing and await notebook.registry_id() == identity
        assert await notebook.instruments(exchange="bybit", market="linear") == ()
        assert await notebook.readiness()
    monkeypatch.setenv("FINTHESIS_RESEARCH_DATA_ROOT", str(workspace / "elsewhere"))
    with pytest.raises(WorkflowError, match="data root"):
        await notebook.runs.list()


@pytest.mark.asyncio
async def test_archive_discovery_download_and_reuse(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    calls: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/"):
            return httpx.Response(
                200,
                text='<pre><a href=../>../</a><a href="BTCUSDT-2026-09-01.csv.gz">file</a></pre>',
            )
        return httpx.Response(
            200, stream=httpx.ByteStream(gzip.compress(b"id,timestamp,price,volume,side,rpi\n"))
        )

    install_http(monkeypatch, serve)
    assert "bybit" in await ft.exchanges()
    assert "spot" in await ft.markets(exchange="bybit")
    recipe = ft.acquisition(
        exchange="bybit",
        market="spot",
        instruments=["BTCUSDT"],
        streams=["trades"],
        start="2026-09-01",
        end="2026-09-02",
    )
    assert (await recipe.plan()).report["cache_only"]
    assert not calls
    assert (await recipe.map()).require_success().report["requests"][0]["archives_found"] == 1
    events: list[Progress] = []
    raw = await ft.download(
        exchange="bybit",
        market="spot",
        instruments=["BTCUSDT"],
        streams=["trades"],
        start="2026-09-01",
        end="2026-09-02",
        progress=events.append,
    )
    assert raw.require_success().run_id and len(raw.archive_ids) == 1
    assert any(event.run_id == raw.run_id and event.state == "running" for event in events)
    assert (await recipe.run()).archive_ids == raw.archive_ids
    assert (await recipe.plan(verify_local=True)).report["sampled_archives"][0][
        "state"
    ] == "verified_reusable"
    assert len(calls) == 2
    assert not ft.recipes("acquisition")
    assert len(await ft.runs.list(operation="acquisition")) == 3


@pytest.mark.asyncio
async def test_cancellation_releases_workspace_and_retains_evidence(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    started = asyncio.Event()

    async def hold(request: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    install_http(monkeypatch, hold)
    recipe = ft.acquisition(
        exchange="bybit",
        market="spot",
        instruments=["BTCUSDT"],
        streams=["trades"],
        start="2026-09-01",
        end="2026-09-02",
    )
    events: list[Progress] = []
    task = asyncio.create_task(recipe.run(progress=events.append))
    async with asyncio.timeout(10):
        await started.wait()
        with pytest.raises(WorkflowError, match="holds"):
            await recipe.run()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    with WorkspaceOwnership(ProjectPaths.resolve(root=workspace)):
        assert not ft.recipes("acquisition")
    run_id = next(event.run_id for event in events if event.run_id)
    assert (await ft.runs.list())[0].status in {"cancelled", "interrupted"}
    assert await ft.runs.report(run_id)


@pytest.mark.asyncio
async def test_external_import_and_reuse(workspace: Path) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    root = ROOT / "docs/content/examples/catalogue"
    config = ImportConfig(
        source_key="sample",
        root=str(root),
        files=["synthetic-trades.csv"],
        data_type="trades",
        identity=ImportIdentity(
            exchange="example_exchange",
            market_category="equity",
            instrument_type="equity",
            symbol="SYN",
        ),
    )
    recipe = ft.recipe(config)
    assert (await recipe.inspect()).report["total_inputs"] == 1
    assert (await recipe.validate()).status == "valid"
    assert (await recipe.plan()).status == "planned"
    failure = await recipe.run()
    assert failure.status == "failed" and failure.run_id
    with pytest.raises(WorkflowError) as error:
        failure.require_success()
    assert error.value.run_id == failure.run_id
    await ft.catalogue.add(Exchange(code="example_exchange", name="Example"))
    await ft.catalogue.add(
        Instrument(
            exchange="example_exchange",
            instrument_type="equity",
            market_category="equity",
            symbol="SYN",
            base_asset="SYN",
            quote_asset="USD",
        )
    )
    result = (await recipe.run()).require_success()
    assert len(result.archive_ids) == 1
    assert (await recipe.run()).archive_ids == result.archive_ids


@pytest.mark.asyncio
async def test_external_declarations_profiles_registration_and_exact_inputs(
    workspace: Path,
) -> None:
    if os.getenv("FINTHESIS_TEST_PIPELINE") != "1":
        pytest.skip("Set FINTHESIS_TEST_PIPELINE=1 to use the managed normalization Engine.")
    paths = ProjectPaths.resolve(root=workspace)
    original = ProjectPaths.resolve(root=ROOT)
    binary = resolve(original, "normalize")
    paths.bin_dir.mkdir()
    shutil.copy2(binary, paths.bin_dir / binary.name)
    shutil.copy2(original.bin_dir / "manifest.json", paths.bin_dir / "manifest.json")
    paths.engine_config_dir.mkdir(parents=True)
    shutil.copy2(
        ROOT / "scripts/install/runtime/normalize.toml", paths.engine_config_dir / "normalize.toml"
    )
    shutil.copytree(original.engine_config_dir / "normalize", paths.engine_config_dir / "normalize")
    ft = Workflows.open(project_root=workspace, testing=True)
    root = ROOT / "docs/content/examples/catalogue"
    profile = "example_exchange.equity.equity.trades"
    source = root / (profile + ".toml")
    start = datetime(2024, 10, 28, tzinfo=UTC)
    end = start + timedelta(days=1)
    reference = "example_exchange.equity.equity.SYN"
    venue = Exchange(code="example_exchange", name="Example")
    assert await ft.catalogue.preview(venue)
    await ft.catalogue.add(venue)
    await ft.catalogue.add(
        Instrument(
            exchange=venue.code,
            instrument_type="equity",
            market_category="equity",
            symbol="SYN",
            base_asset="SYN",
            quote_asset="USD",
        )
    )
    await ft.catalogue.add(
        Specification(
            instrument=reference,
            quantity_type="base",
            tick_size=Decimal("0.01"),
            valid_from=start,
            valid_to=end,
            provenance="Maintained synthetic example",
        )
    )
    checked = await ft.profiles.validate(source)
    await ft.profiles.register(profile, source, expected_sha256=checked["sha256"])
    assert await ft.profiles.list(exchange=venue.code) == (profile,)
    assert (await ft.profiles.inspect(profile))["sha256"] == checked["sha256"]
    assert await ft.profiles.sample(root / "synthetic-trades.csv")
    model = RegistrationRecipe.model_validate(
        {
            "registration": {"version": 1, "name": "sample"},
            "source": {
                "key": "example",
                "provider": "Example",
                "product": "Sample",
                "root": str(root),
                "provenance": "Synthetic",
            },
            "inputs": [
                {
                    "instrument": reference,
                    "profile": profile,
                    "content": "trades",
                    "files": ["synthetic-trades.csv"],
                }
            ],
            "coverage": {"start": start, "end": end},
        }
    )
    recipe = ft.recipe(model)
    assert (await recipe.inspect()).report["inventory"]
    assert (await recipe.validate()).require_success().report["bindings"]
    assert (await recipe.plan()).status == "planned"
    registered = (await recipe.run()).require_success()
    assert len(registered.archive_ids) == 1
    exact = await ft.normalization(registered)
    assert (await exact.validate()).status == "valid"


@pytest.mark.asyncio
async def test_validation_and_registration_diagnostics(workspace: Path) -> None:
    from forge.workflows import Result

    ft = Workflows.open(project_root=workspace, testing=True)
    inputs = ft.pipeline().acquire(
        exchange="bybit",
        market="linear",
        instruments=["BTCUSDT"],
        streams=["trades"],
        start="2026-10-27",
        end="2026-10-30",
    )
    with pytest.raises(WorkflowError):
        inputs.normalize(ranking_policy="invalid policy")
    with pytest.raises(WorkflowError):
        inputs.normalize().merge().convert(target="USDT", max_staleness_ns=-1)
    with pytest.raises(WorkflowError):
        ft.parse("pipeline", inputs.normalize().merge().to_toml(), name="../invalid")
    with pytest.raises(WorkflowError) as missing:
        await ft.register("normalize", workspace / "missing.json")
    assert missing.value.action == "register"
    with pytest.raises(WorkflowError) as error:
        await ft.execute("merge", workspace / "missing.json")
    assert error.value.action == "execute"
    for state in ("pending", "failed"):
        receipt = Result.from_report(
            "normalize",
            "register",
            {"registration": state, "execution_registry_warning": "index deferred"},
            await ft.registry_id(),
            workspace / "data",
        )
        assert receipt.status == state
        assert receipt.warnings == ("index deferred",)
        with pytest.raises(WorkflowError):
            receipt.require_success()
