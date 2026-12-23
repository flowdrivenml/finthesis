"""Adapter coverage for opt-in Rust observers. No desktop process is launched."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest

from forge.cli.commands import conversion, merge, normalization, pipeline
from forge.cli.main import build_parser, main
from forge.historical.engine import monitor
from forge.workflows import Progress, WorkflowError, Workflows
from forge.workflows import session as workflows

from .test_pipeline_presentation import install

pytestmark = [pytest.mark.integration, pytest.mark.database]

ACTIONS = (
    "normalize run",
    "normalize execute",
    "merge run",
    "convert run",
    "pipeline run",
    "pipeline resume",
)


@pytest.fixture
def observed(monkeypatch: pytest.MonkeyPatch) -> list[monitor.Session]:
    sessions: list[monitor.Session] = []

    def launch(session: monitor.Session) -> bool:
        sessions.append(session)
        return False

    monkeypatch.setattr(monitor.Session, "launch", launch)
    return sessions


def interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)


@pytest.mark.parametrize("command", ACTIONS)
def test_monitor_rejected_before_planning(
    workspace: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    root = ["--project-root", str(workspace)]
    args = [*command.split(), "example", "--testing", "--tui"]
    assert main([*root, "--json", *args]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "--json" in json.loads(output.err)["error"]["message"]
    assert main([*root, *args]) == 2
    assert "interactive terminal" in capsys.readouterr().err
    assert not (workspace / "data").exists()


def test_monitor_rejects_nonexecution_and_silent_modes(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = ["--project-root", str(workspace)]
    for args in (
        ["normalize", "execute", "example", "--dry-run"],
        ["pipeline", "run", "example", "--stop-after", "normalize.prepare"],
    ):
        assert main([*root, *args, "--testing", "--tui"]) == 2
        assert "requires execution" in capsys.readouterr().err
    silent = workspace / "silent.toml"
    silent.write_text('[presentation]\nmode="silent"\n')
    assert (
        main([*root, "--config", str(silent), "merge", "run", "example", "--testing", "--tui"]) == 2
    )
    assert "presentation.mode" in capsys.readouterr().err
    assert not (workspace / "data").exists()
    for tokens in (
        "tui",
        "merge prepare example --tui",
        "pipeline plan example --tui",
        "acquisition download example --tui",
    ):
        with pytest.raises(SystemExit) as error:
            build_parser().parse_args(tokens.split())
        assert error.value.code == 2


@pytest.mark.parametrize("family", ["normalize", "merge", "convert"])
def test_inline_submissions_use_async_supervision(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    observed: list[monitor.Session],
    family: str,
) -> None:
    interactive(monkeypatch)
    prepared = workspace / "prepared.json"
    prepared.write_text("{}")
    execution = AsyncMock(return_value={"status": "complete", "execution_id": "example"})
    if family == "normalize":
        monkeypatch.setattr(normalization, "execute_async", execution)
    elif family == "merge":
        monkeypatch.setattr(merge.service, "execute_async", execution)
    else:
        monkeypatch.setattr(
            conversion.service,
            "retained_collection",
            Mock(return_value=(prepared, {"sources": []}, {})),
        )
        monkeypatch.setattr(conversion, "execute", execution)
    assert (
        main(["--project-root", str(workspace), family, "run", str(prepared), "--testing", "--tui"])
        == 0
    )
    execution.assert_awaited_once()
    assert execution.await_args is not None
    assert execution.await_args.args[1] == prepared
    assert not execution.await_args.kwargs.get("standalone")
    if family == "convert":
        assert execution.await_args.kwargs["embedded"]
    (session,) = observed
    assert session.inline and session.operation == family
    assert session.state == "complete"


def test_inline_resume_and_cancel(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    observed: list[monitor.Session],
) -> None:
    interactive(monkeypatch)
    source = install(workspace)
    args = ["--project-root", str(workspace), "pipeline"]
    runner = AsyncMock(return_value={"state": "blocked"})
    monkeypatch.setattr(pipeline, "run_pipeline", runner)
    monkeypatch.setattr(pipeline, "display", Mock())
    assert main([*args, "run", source.name, "--testing", "--tui"]) == 2
    assert runner.await_args is not None
    run = runner.await_args.args[0]
    assert '"tui"' not in Path(run.report["resolved_plan"]).read_text()
    assert observed[0].state == "failed" and observed[0].message == "blocked"
    runner.side_effect = asyncio.CancelledError
    assert main([*args, "resume", run.report["run_id"], "--testing", "--tui"]) == 130
    assert len(observed) == 2 and observed[1].state == "cancelled"


@pytest.mark.asyncio
async def test_notebook_monitor_keeps_execution_and_callbacks_separate(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    observed: list[monitor.Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    ft = Workflows.open(project_root=workspace, testing=True)
    inputs = ft.pipeline().acquire(
        exchange="bybit",
        market="linear",
        instruments=["BTCUSDT"],
        streams=["trades"],
        start="2026-10-27",
        end="2026-10-30",
    )
    recipe = inputs.normalize().merge()
    with pytest.raises(WorkflowError, match="processing run"):
        await inputs.acquisition().run(monitor="terminal")
    with pytest.raises(WorkflowError, match="processing run"):
        await recipe.run(monitor="terminal", stop_after="normalize.prepare")
    with pytest.raises(WorkflowError, match="separate terminal"):
        await recipe.run(monitor=cast(Any, "inline"))
    with pytest.raises(WorkflowError, match="separate terminal"):
        await ft.normalize([1], monitor=cast(Any, True))
    assert not observed
    prepared = workspace / "prepared.json"
    prepared.write_text("{}")
    events: list[Progress] = []
    runner = AsyncMock(return_value={"status": "complete"})
    monkeypatch.setattr(workflows, "workflow", runner)
    initial = await recipe.run()
    assert not observed
    result = await recipe.run(monitor="terminal", progress=events.append)
    assert initial == result
    assert [event.state for event in events] == ["starting", "completed"]
    await ft.resume("retained", monitor="terminal")
    await ft.execute("merge", prepared, monitor="terminal")
    assert [entry.operation for entry in observed] == ["pipeline", "pipeline", "merge"]
    assert all(not entry.inline and entry.state == "complete" for entry in observed)
    for call in runner.await_args_list:
        assert {"monitor", "tui"}.isdisjoint(call.args[1])
    runner.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await recipe.run(monitor="terminal")
    assert observed[-1].state == "cancelled"
    assert not ft.recipes("pipeline")
    streams = capsys.readouterr()
    assert not streams.out and not streams.err


@pytest.mark.asyncio
async def test_missing_desktop_is_a_warning_outside_retained_evidence(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitor, "terminal_command", Mock(return_value=[]))
    response = {"status": "complete", "registration": "pending"}
    monkeypatch.setattr(workflows, "workflow", AsyncMock(return_value=response))
    ft = Workflows.open(project_root=workspace, testing=True)
    result = await ft.resume("retained", monitor="terminal")
    assert result.status == "partial"
    assert result.monitor_warning in result.warnings and "terminal" in result.monitor_warning
    assert result.report == {"status": "complete", "registration": "pending"}
