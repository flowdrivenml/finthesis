"""Real chain: browser session -> FINTHESIS_MONITOR_DIR -> Engine frame.json -> Studio endpoint."""

import asyncio
import gzip
import json
import os
import subprocess
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from forge.application.controller import Operation
from forge.catalog.models import Specification
from forge.catalog.service import add_specification
from forge.historical.archives.config import (
    AcquisitionConfig,
    AcquisitionInterval,
    ArchiveRequest,
    ArchiveScope,
)
from forge.historical.archives.models import DiscoveredArchive
from forge.historical.archives.registry import register_remote_archive
from forge.historical.archives.storage.acquire import root_key
from forge.historical.engine import monitor
from forge.historical.engine.managed import checksum
from forge.historical.normalization.batch import plan_batch, publish_batch
from forge.markets.models import Instrument, obj
from forge.markets.repository import save_instrument
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext, build_context
from forge.studio import operations

pytestmark = [pytest.mark.integration]

ROOT = Path(__file__).resolve().parents[4]
BINARIES = (
    Path(os.environ.get("FINTHESIS_TEST_NORMALIZE_BINARY", ROOT / ".bin/finthesis-normalize")),
    ROOT / "target/debug/finthesis-normalize",
)
BASE = datetime(2026, 10, 27, tzinfo=UTC)


async def synthetic_batch(database: AsyncConnection[TupleRow], root: Path) -> Path:
    """One registered placeholder archive, planned into a batch the Engine can open."""
    paths = ProjectPaths(root=root, data_root=root / "data")
    await save_instrument(
        database,
        Instrument(
            exchange="bybit",
            market="spot",
            symbol="FRAMEUSDT",
            base="BTC",
            quote="USDT",
            tick_size=Decimal("0.01"),
        ),
        BASE,
    )
    day = AcquisitionInterval(start=BASE, end=BASE + timedelta(days=1))
    await add_specification(
        database,
        Specification(
            instrument="bybit.spot.spot.FRAMEUSDT",
            valid_from=day.start,
            valid_to=day.end,
            tick_size=Decimal("0.01"),
            quantity_type="base",
            provenance="Synthetic frame fixture",
        ),
    )
    request = ArchiveRequest(
        exchange="bybit",
        instrument_type="spot",
        market_category="spot",
        data_type="trades",
        scope=ArchiveScope(kind="instrument", identifier="FRAMEUSDT"),
    )
    remote = await register_remote_archive(
        database,
        DiscoveredArchive(
            request=request, source_object_key="frame", filename="fixture", interval=day
        ),
    )
    archive = paths.raw_dir / f"{remote.id}/input.bin"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(gzip.compress(b"fixture", mtime=0))
    await database.execute(
        """INSERT INTO historical_local_archives(remote_archive_id,storage_root_key,relative_path,
        status,bytes_written,sha256,downloaded_at) VALUES(?,?,?,'complete',?,?,?)""",
        (
            remote.id,
            root_key(paths.raw_dir),
            f"{remote.id}/input.bin",
            archive.stat().st_size,
            checksum(archive),
            BASE,
        ),
    )
    plan = await plan_batch(database, paths, AcquisitionConfig(interval=day, requests=[request]))
    runtime = paths.runtime_config("normalize")
    runtime.parent.mkdir(parents=True, exist_ok=True)
    runtime.write_bytes(
        (ROOT / "engine/src/shared/historical/config/fixtures/runtime.toml").read_bytes()
    )
    publish_batch(paths, plan, obj(json.loads(json.dumps(plan.report, default=str))))
    return plan.run / "normalize-batch.json"


@pytest_asyncio.fixture
async def studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, Any, ApplicationContext]]:
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge" / "pyproject.toml").write_text("")
    (tmp_path / "engine").mkdir()
    context = build_context(project_root=tmp_path, testing=True)
    captured: dict[str, Any] = {}
    real_controller = operations.Controller

    def capturing(*args: Any, **kwargs: Any) -> Any:
        instance = real_controller(*args, **kwargs)
        captured["owner"] = instance
        return instance

    monkeypatch.setattr(operations, "Controller", capturing)
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        yield session, captured["owner"], context
    await operations.shutdown()


@pytest.mark.asyncio
async def test_real_engine_frame_reaches_studio_endpoint(
    studio: tuple[httpx.AsyncClient, Any, ApplicationContext],
    database: AsyncConnection[TupleRow],
    tmp_path: Path,
) -> None:
    client, owner, context = studio
    binary = next((path for path in BINARIES if path.is_file()), None)
    if binary is None:
        pytest.skip("Build finthesis-normalize with the monitor-tui feature.")
    batch = await synthetic_batch(database, tmp_path / "data-source")
    operation_id = "real-frame-op"
    owner.history.append(
        Operation(operation_id, "normalize execute", reference="example", environment="testing")
    )
    try:
        async with monitor.observe(
            context.paths, "testing · normalize execute · example", "browser", key=operation_id
        ) as session:
            assert session is not None and session.browser
            assert session._observer is None  # no external terminal
            assert monitor.session_for(operation_id) is session
            argv = [
                str(binary),
                "--batch",
                str(batch),
                "--result-file",
                str(tmp_path / "result.json"),
                # The checkout's own runtime file is local and absent from a fresh clone.
                "--config",
                str(tmp_path / "data-source/data/.config/engine/normalize.toml"),
            ]
            env = monitor.environment(argv, context.paths.root, binary.parent, execute=True)
            assert "FINTHESIS_MONITOR_DIR" in env
            proc = await asyncio.create_subprocess_exec(
                *argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            output, errors = await asyncio.wait_for(proc.communicate(), timeout=120)
            # Re-running a completed batch may fail on output collision; the
            # native frame is produced before any persistence step.
            frame_path = session.directory / "frame.json"  # type: ignore[union-attr]
            assert frame_path.is_file(), (proc.returncode, output[-2000:], errors[-2000:])
            raw = json.loads(frame_path.read_text())
            assert raw["version"] == 1 and raw["width"] > 0 and raw["height"] > 0
            assert len(raw["indices"]) == raw["width"] * raw["height"]
            response = await client.get(f"/operations/{operation_id}/frame")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["frame"]["width"] == raw["width"]
            assert payload["frame"]["height"] == raw["height"]
            assert payload["frame"]["palette"]
            assert payload["stage"] == "normalize"
    finally:
        owner.history.clear()


@pytest.mark.asyncio
async def test_navigation_writes_native_protocol_file(
    studio: tuple[httpx.AsyncClient, Any, ApplicationContext],
) -> None:
    client, owner, context = studio
    operation_id = "nav-op"
    owner.history.append(
        Operation(operation_id, "normalize execute", reference="example", environment="testing")
    )
    try:
        async with monitor.observe(
            context.paths, "testing · normalize execute · example", "browser", key=operation_id
        ) as session:
            assert session is not None
            (session.directory / "frame.json").write_text(  # type: ignore[union-attr]
                json.dumps(
                    {
                        "version": 1,
                        "engine": 4242,
                        "width": 80,
                        "height": 24,
                        "palette": [],
                        "indices": [],
                    }
                )
            )
            response = await client.post(
                f"/operations/{operation_id}/navigation", json={"action": "down"}
            )
            assert response.status_code == 200, response.text
            written = json.loads((session.directory / "navigation").read_text())  # type: ignore[union-attr]
            assert written["engine"] == 4242 and written["sequence"] == 1
            assert written["recent"] == [1]
            bad = await client.post(
                f"/operations/{operation_id}/navigation", json={"action": "rm -rf /"}
            )
            assert bad.status_code == 422
    finally:
        owner.history.clear()
