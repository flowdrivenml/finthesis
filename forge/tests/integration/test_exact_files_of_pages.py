"""Massive's and Kalshi's notebooks note their files, and old ones are pointed out."""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from forge.datastore import reads
from forge.getdata import notebook
from forge.getdata.more import massive
from forge.getdata.more import notebooks as more
from forge.lab import projects
from forge.startup.context import ApplicationContext
from forge.studio import my_data, my_reads
from forge.tests.integration.test_datastore import context
from forge.tests.unit.getdata.more_sources import run
from forge.tests.unit.getdata.test_kalshi import MARCH_2, MARKET, Kalshi, ready
from forge.tests.unit.getdata.test_massive import STOCK, Massive
from forge.tests.unit.getdata.test_massive import ready as massive_ready

__all__ = ["context"]

LATER = MARCH_2 + timedelta(days=1)


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(massive, "PACE", 1000.0)
    for name in ("FINTHESIS_RESEARCH_PROJECT_DIR", "JPY_SESSION_NAME"):
        monkeypatch.delenv(name, raising=False)


def checkout(context: ApplicationContext) -> Path:
    """Where the pretend downloads go: the same data as the project's."""
    return context.paths.data_root.parent


def cell(project: projects.Project, code: str, variable: str) -> Any:
    """The code as a cell of the project's notebook, in a process that just started."""
    reads._session.clear()  # pyright: ignore[reportPrivateUsage]
    reads._said.clear()  # pyright: ignore[reportPrivateUsage]
    names: dict[str, Any] = {"__file__": str(project.directory / "notebooks/n.py")}
    exec(code, names)
    return names[variable]


def noted(project: projects.Project) -> reads.Note:
    (note,) = reads.load(project.directory, "notebooks/n.py").reads
    return note


def choose(context: ApplicationContext, project: projects.Project, name: str, use: str) -> None:
    (read,) = my_reads.readers(context, [("raw", name)])
    body = {"id": read.id, "project": project.id, "notebook": "notebooks/n.py", "use": use}
    my_reads.choose(context, my_reads.MyChoice.model_validate(body))


@pytest.mark.parametrize("data", ["bars-1m", "trades"])
def test_massive_notes_its_files_and_offers_the_same_ones(
    context: ApplicationContext, capsys: pytest.CaptureFixture[str], data: str
) -> None:
    ctx = massive_ready(checkout(context), Massive())
    project = projects.initialize(context.paths, "night")
    (project.directory / "notebooks").mkdir(exist_ok=True)
    (project.directory / "notebooks/n.py").write_text("")
    run(ctx, STOCK, data, MARCH_2, MARCH_2)
    name = STOCK.dataset(data)
    folder = ctx.data.folder("raw", name)

    def rows() -> int:
        source = notebook.Source(STOCK, folder, MARCH_2, LATER, data)
        code, variable, _ = notebook.loader(source, "")
        return len(cell(project, code, variable))

    before = rows()
    assert noted(project).files
    capsys.readouterr()
    # Asked again, a day now holds other answers.
    server = Massive()
    ctx = massive_ready(checkout(context), server, refresh=True)
    run(ctx, STOCK, data, MARCH_2, LATER)
    after = rows()
    if data == "trades":
        # The cell opens one day, and that day's file is the same or said to differ.
        assert after == before
    else:
        assert after > before
        assert "this now reads" in capsys.readouterr().out
        (read,) = my_reads.readers(context, [("raw", name)])
        assert "1 more day" in read.different
        choose(context, project, name, "same")
        assert rows() == before
        choose(context, project, name, "new")
        assert rows() == after


def test_kalshi_keeps_the_market_as_it_was(context: ApplicationContext) -> None:
    server = Kalshi()
    ctx = ready(checkout(context), server)
    project = projects.initialize(context.paths, "night")
    (project.directory / "notebooks").mkdir(exist_ok=True)
    (project.directory / "notebooks/n.py").write_text("")
    run(ctx, MARKET, "trades", MARCH_2, MARCH_2)
    name = MARKET.dataset("trades")
    folder = ctx.data.folder("raw", name)
    look = "\n".join(
        [
            "import json",
            "from datetime import UTC, date, datetime, timedelta",
            "from pathlib import Path",
            "import polars as pl",
            notebook._HEAD,  # pyright: ignore[reportPrivateUsage]
            next(h for h, g in more.GIVEN.items() if "kalshi_files" in g),
            f"said = kalshi_files({str(folder)!r})[0].get('result')",
        ]
    )
    assert not cell(project, look, "said")
    assert any(f.name.startswith("market.") for f in noted(project).files)

    server.result = "yes"
    ctx = ready(checkout(context), server)
    run(ctx, MARKET, "trades", MARCH_2, date(2026, 3, 5))
    assert cell(project, look, "said") == "yes"
    (read,) = my_reads.readers(context, [("raw", name)])
    assert read.different
    choose(context, project, name, "same")
    assert not cell(project, look, "said")
    choose(context, project, name, "new")
    assert cell(project, look, "said") == "yes"


OLD = """def massive_rows(folder, day=None):
    folder = Path(folder)
    dataset = json.loads((folder / "dataset.json").read_text())
    latest = max(dataset["versions"], key=lambda version: version["version"])
    rows = []
    for file in sorted(latest["files"], key=lambda file: file.get("key") or file["path"]):
        rows += json.loads((folder / file["path"]).read_text()).get("results") or []
    return pl.from_dicts(rows, infer_schema_length=None)"""


def test_an_old_notebook_is_pointed_out_and_left_alone(context: ApplicationContext) -> None:
    ctx = massive_ready(checkout(context), Massive())
    project = projects.initialize(context.paths, "night")
    run(ctx, STOCK, "bars-1m", MARCH_2, MARCH_2)
    name = STOCK.dataset("bars-1m")
    folder = str(ctx.data.folder("raw", name))
    head = notebook._HEAD  # pyright: ignore[reportPrivateUsage]
    old = notebook.single("jupyter", f"{head}\n\n{OLD}\n\nbars = massive_rows({folder!r})", "")
    path = project.directory / "notebooks/old.ipynb"
    path.parent.mkdir(exist_ok=True)
    path.write_text(old)

    (found,) = my_data.behind(context, [("raw", name)])
    assert (found.needs_cell, found.notebook, found.dataset) == (True, "notebooks/old.ipynb", name)
    assert path.read_text() == old

    # As the button asks it, through the route and its lock on the workspace.
    app = FastAPI()
    app.include_router(my_data.router(context))
    body = {"kind": "raw", "name": name, "project": project.id, "notebook": found.notebook}
    with TestClient(app) as studio:
        said = studio.post("/my-data/notebook", json=body)
        assert said.status_code == 200, said.text
        assert said.json()["added"]
        assert not studio.post("/my-data/notebook", json=body).json()["added"]
    cells = json.loads(path.read_text())["cells"]
    assert cells[: len(json.loads(old)["cells"])] == json.loads(old)["cells"]
    assert my_data.behind(context, [("raw", name)]) == []
