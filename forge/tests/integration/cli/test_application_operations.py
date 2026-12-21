"""Contract checks for the in-process application boundary."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

from forge.application.actions import BY_KEY, WORKFLOW_CONTROLS
from forge.application.controller import Controller
from forge.startup.context import build_context


def test_core_operations_do_not_start_or_import_clients() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
import forge.application.configuration, forge.application.controller, forge.application.profiles
for name in ('textual','forge.tui','forge.studio','fastapi','marimo','jupyterlab'):
    assert name not in sys.modules, name
""",
        ],
        check=True,
    )
    for family, actions in WORKFLOW_CONTROLS.items():
        for action in actions:
            assert f"{family} {action}" in BY_KEY


@pytest.mark.asyncio
async def test_emergency_stop_drains_only_owned_operation(workspace: Path) -> None:
    owner = Controller(build_context(project_root=workspace, testing=True))
    entered = asyncio.Event()
    drained = asyncio.Event()

    async def work() -> None:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            drained.set()

    other = asyncio.create_task(asyncio.Event().wait())
    try:
        job = owner.launch(BY_KEY["pipeline run"], {}, apply=work)
        await asyncio.wait_for(entered.wait(), 2)
        assert await owner.emergency_stop()
        assert drained.is_set()
        assert (await job).state == "interrupted"
        assert not other.done()
        with pytest.raises(ValueError, match="Emergency"):
            owner.launch(BY_KEY["pipeline run"], {})
    finally:
        other.cancel()
        await asyncio.gather(other, return_exceptions=True)
