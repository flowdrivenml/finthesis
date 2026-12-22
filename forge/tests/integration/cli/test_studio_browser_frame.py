"""Real chain: browser session -> FINTHESIS_MONITOR_DIR -> Engine frame.json -> Studio endpoint."""

import asyncio
import json
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from forge.application.controller import Operation
from forge.historical.engine import monitor
from forge.startup.context import ApplicationContext, build_context
from forge.studio import operations

pytestmark = [pytest.mark.integration]

ROOT = Path(__file__).resolve().parents[4]
BATCH = ROOT / "data/runs/normalize-a4bfc9ee6e351a692e6b/normalize-batch.json"
BINARY = ROOT / ".bin/finthesis-normalize"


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
    tmp_path: Path,
) -> None:
    client, owner, context = studio
    assert BATCH.is_file() and BINARY.is_file()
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
            batch = json.loads(BATCH.read_text())
            batch["run_directory"] = str(tmp_path / "run")
            batch["batch_path"] = str(tmp_path / "run" / "normalize-batch.json")
            (tmp_path / "run").mkdir(exist_ok=True)
            (tmp_path / "run" / "normalize-batch.json").write_text(json.dumps(batch))
            argv = [str(BINARY), "--batch", str(tmp_path / "run" / "normalize-batch.json"), "--result-file", str(tmp_path / "result.json")]
            env = monitor.environment(argv, context.paths.root, BINARY.parent, execute=True)
            assert "FINTHESIS_MONITOR_DIR" in env
            proc = await asyncio.create_subprocess_exec(
                *argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            await asyncio.wait_for(proc.communicate(), timeout=120)
            # Re-running a completed batch may fail on output collision; the
            # native frame is produced before any persistence step.
            frame_path = session.directory / "frame.json"  # type: ignore[union-attr]
            assert frame_path.is_file()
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
            Path("/tmp/real-frame-response.json").write_text(json.dumps(payload))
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
                json.dumps({"version": 1, "engine": 4242, "width": 80, "height": 24, "palette": [], "indices": []})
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
