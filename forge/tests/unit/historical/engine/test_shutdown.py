"""Owned process cleanup on emergency stop."""

import asyncio
import sys
from pathlib import Path

import pytest

from forge.historical.engine.process import supervise


@pytest.mark.asyncio
async def test_owned_group_escalation_stops_multiple_workers(tmp_path: Path) -> None:
    from forge.historical.engine.process import Shutdown, shutdown

    # Pipe EOF after escalation also requires both workers to stop.
    worker = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)"
    coordinator = (
        "import signal,subprocess,sys,time; from pathlib import Path; "
        "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        "children=[subprocess.Popen([sys.executable,'-c',sys.argv[1]]) for _ in range(2)]; "
        "Path('group-ready').touch(); time.sleep(60)"
    )
    state = Shutdown()
    token = shutdown.set(state)
    try:
        execution = asyncio.create_task(
            supervise([sys.executable, "-c", coordinator, worker], tmp_path, tmp_path)
        )
    finally:
        shutdown.reset(token)
    async with asyncio.timeout(5):
        while not (tmp_path / "group-ready").exists():  # noqa: ASYNC110
            await asyncio.sleep(0.02)
    assert state.process_count() == 1
    state.emergency = True
    execution.cancel()
    assert await asyncio.wait_for(execution, timeout=3) == (-9, True)
    assert state.process_count() == 0
