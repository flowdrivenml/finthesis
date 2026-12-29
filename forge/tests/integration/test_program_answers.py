"""A notebook's saved result against a program's run, and measuring."""

import runpy
import subprocess
from pathlib import Path

import pytest

from forge.datastore.store import StoreError
from forge.lab import projects
from forge.lab.programs import answers, runs, starters, worker
from forge.shared.database.connection import database_environment
from forge.startup.context import ApplicationContext

from .programs_data import BARS, add_bars, workspace
from .programs_data import project as new_project

NOTEBOOK = """
from forge.datastore import data, save_result

frame = data("demo/btc-usdt/bars").sort("event_time").head({rows}).collect()
save_result(frame, "idea")
"""


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ApplicationContext:
    context = workspace(tmp_path / "checkout")
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(context.paths.root))
    add_bars(context)
    return context


@pytest.fixture
def project(context: ApplicationContext) -> projects.Project:
    return new_project(context)


def notebook(project: projects.Project, rows: int) -> None:
    file = project.directory / "notebooks" / "idea.py"
    file.parent.mkdir(exist_ok=True)
    file.write_text(NOTEBOOK.format(rows=rows))
    with database_environment(testing=True):
        runpy.run_path(str(file))


def test_a_notebook_and_a_program(context: ApplicationContext, project: projects.Project) -> None:
    identity = starters.create(project, starters.plan("sql", "same idea", {"bars": BARS}))
    child = subprocess.run(
        worker.command(context, project, identity, times=5),
        env=worker.process_environment(),
        capture_output=True,
        timeout=120,
    )
    assert child.returncode == 0, child.stderr
    assert len(runs.listing(project, identity)) == 5

    notebook(project, 100)
    listed = {item.title: item.answer for item in answers.listed(project)}
    saved = listed["results/idea.parquet from notebooks/idea.py"]
    program = listed["same idea, run 5: result.parquet"]
    _, keys, tolerance = answers.columns(project, saved, program)
    assert keys == ["market", "event_time", "interval"] and tolerance == "0.000000001"
    result, same, said, speed = answers.check(project, saved, program, keys, False, tolerance)
    assert (result.answer, same, speed) == ("same", True, None), result
    assert said == f"Both read the same files of {BARS}."

    notebook(project, 99)
    result, *_ = answers.check(project, saved, program, keys, False, tolerance)
    assert (result.answer, result.only_second) == ("different", 1)

    # Changed by something else: what it was made from is no longer known.
    file = project.directory / "results" / "idea.parquet"
    file.write_bytes(file.read_bytes() + b" ")
    _, same, said, _ = answers.check(project, saved, program, keys, False, tolerance)
    assert same is None and "not known" in said

    for bad in ("../project.toml", "idea.parquet.from.json", "gone.csv"):
        with pytest.raises(Exception, match="not there"):
            answers.columns(project, answers.ResultRef(file=bad), program)


def test_speed_is_said_only_after_enough_runs(
    context: ApplicationContext, project: projects.Project
) -> None:
    refs: list[answers.ResultRef] = []
    for name, times in (("one", 1), ("two", 1)):
        identity = starters.create(project, starters.plan("sql", name, {"bars": BARS}))
        subprocess.run(
            worker.command(context, project, identity, times=times),
            env=worker.process_environment(),
            capture_output=True,
            check=True,
            timeout=120,
        )
        refs.append(answers.ResultRef(program=identity, number=1, file="result.parquet"))
    *_, speed = answers.check(project, refs[0], refs[1], ["event_time"], False, "0")
    assert speed and speed.said.startswith("Measure again")
    assert [t.runs for t in speed.timings] == [1, 1]


def test_save_result_outside_a_notebook() -> None:
    from forge.datastore import save_result

    with pytest.raises(StoreError, match="notebook of a project"):
        save_result(None, "x")
