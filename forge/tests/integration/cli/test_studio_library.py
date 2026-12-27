"""Saved covers and the Scratchpad, including refused moves and older projects."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from forge.lab import covers, editors, notebooks, projects, scratchpad, starters
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context

pytestmark = pytest.mark.integration


def change(
    paths: ProjectPaths,
    project: projects.Project,
    file: str,
    action: notebooks.Action,
    **values: object,
) -> str | None:
    version = notebooks.inspect(project, file).version
    return notebooks.change(paths, project, file, version, action, **values)  # type: ignore[arg-type]


def test_covers_follow_a_notebook(workspace: Path) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    a = projects.initialize(paths, "one")
    b = projects.initialize(paths, "two")
    editors.notebook(paths, a.id, "book", "jupyter")
    original = (a.directory / "notebooks/book.ipynb").read_bytes()
    # A project from before covers has no file and nothing is created by reading.
    assert covers.load(a).notebooks == {} and not (a.directory / covers.FILE).exists()
    covers.assign(a, "book.ipynb", "funding")
    assert (a.directory / "notebooks/book.ipynb").read_bytes() == original
    change(paths, a, "book.ipynb", "duplicate", name="copy")
    change(paths, a, "copy.ipynb", "rename", name="renamed")
    assert covers.load(a).notebooks == {"book.ipynb": "funding", "renamed.ipynb": "funding"}
    change(paths, a, "renamed.ipynb", "move", target=b, name="renamed")
    assert covers.load(b).notebooks == {"renamed.ipynb": "funding"}
    change(paths, b, "renamed.ipynb", "delete", confirm="renamed.ipynb")
    assert covers.load(b).notebooks == {} and covers.load(a).notebooks == {"book.ipynb": "funding"}
    covers.assign(a, "book.ipynb", None)
    assert covers.load(a).notebooks == {}
    with pytest.raises(FinThesisError):
        covers.assign(a, "missing.ipynb", "gaps")
    # A file removed outside Studio loses its choice at the next save.
    editors.notebook(paths, a.id, "stale", "jupyter")
    covers.assign(a, "stale.ipynb", "basis")
    (a.directory / "notebooks/stale.ipynb").unlink()
    covers.assign(a, "book.ipynb", "gaps")
    assert covers.load(a).notebooks == {"book.ipynb": "gaps"}
    (a.directory / covers.FILE).write_text("not json")
    assert covers.load(a).notebooks == {}


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_scratch_notebooks_can_move_and_keep_their_python(
    workspace: Path, editor: editors.Editor
) -> None:
    pytest.importorskip("marimo")
    paths = ProjectPaths.resolve(root=workspace)
    mine = projects.initialize(paths, "scratchpad")  # The user's own project.
    target = projects.initialize(paths, "target")
    pad, path = scratchpad.create(paths, "quick", editor, "standard")
    assert pad.name == "scratchpad-2" and pad.id != mine.id
    assert not scratchpad.is_scratchpad(mine) and scratchpad.find(paths) == pad
    assert scratchpad.create(paths, "other", editor)[0] == pad
    body = path.read_bytes()
    with pytest.raises((FinThesisError, OSError)):
        scratchpad.create(paths, "quick", editor)
    assert path.read_bytes() == body
    assert not notebooks.inspect(pad, path.name).project_bound
    with pytest.raises(FinThesisError, match="changed"):
        notebooks.change(paths, pad, path.name, "0" * 64, "move", target=target)
    editors.notebook(paths, target.id, "quick", editor)
    with pytest.raises(FinThesisError, match="already in use"):
        change(paths, pad, path.name, "move", target=target, name="quick")
    change(paths, pad, path.name, "move", target=target, name="moved")
    assert (target.directory / "notebooks" / ("moved" + path.suffix)).read_bytes() == body


def test_moving_keeps_an_overridden_environment(workspace: Path) -> None:
    from forge.lab import environments

    paths = ProjectPaths.resolve(root=workspace)
    target = projects.initialize(paths, "target")
    pad, path = scratchpad.create(paths, "quick", "jupyter", "standard")
    assert environments.override(pad, path.name) == "standard"
    change(paths, pad, path.name, "move", target=target, name="quick")
    assert environments.override(target, "quick.ipynb") == "standard"
    assert not environments.override(pad, "quick.ipynb")


@pytest.mark.asyncio
async def test_library_api(workspace: Path) -> None:
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from forge.studio import research

    ctx = build_context(project_root=workspace, testing=True)
    app = FastAPI()
    app.include_router(research.router(ctx))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/projects")).json() == []
        made = await client.post("/scratchpad/notebooks", json={"name": "idea"})
        created = made.raise_for_status().json()
        choice = {"notebook": "idea.py", "topic": "basis"}
        path = f"/projects/{created['project']}/cover"
        (await client.post(path, json=choice)).raise_for_status()
        (pad,) = (await client.get("/projects")).json()
        assert pad["kind"] == "scratchpad" and pad["covers"] == {"idea.py": "basis"}
        bad = await client.post(path, json={**choice, "topic": "profit"})
        assert bad.status_code == 422
        again = await client.post("/scratchpad/notebooks", json={"name": "idea"})
        assert again.status_code == 409
        listed = (await client.get("/research/starters")).raise_for_status().json()
        assert [s["key"] for s in listed] == list(starters.STARTERS)
        unknown = {"name": "a", "starter": "nope"}
        assert (await client.post("/projects", json=unknown)).status_code == 422
        body = {"name": "carry", "starter": "basis-and-carry", "description": "Why"}
        made = (await client.post("/projects", json=body)).raise_for_status().json()
        assert made["description"] == "Why" and len(made["notebooks"]) == 3


@pytest.mark.parametrize("key", list(starters.STARTERS))
def test_starter_notebooks_run_without_data(workspace: Path, key: str) -> None:
    for module in ("marimo", "polars", "altair"):
        pytest.importorskip(module)
    paths = ProjectPaths.resolve(root=workspace)
    project = projects.initialize(paths, "start")
    starters.fill(paths, project, key)
    names = [name + ".py" for name, _ in starters.STARTERS[key].notebooks]
    assert editors.notebooks(project) == sorted(names)
    env = {**os.environ, "FINTHESIS_PROJECT_ROOT": str(workspace)}
    for name in names:
        ran = subprocess.run(
            [sys.executable, str(project.directory / "notebooks" / name)],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert ran.returncode == 0, ran.stderr[-2000:]


@pytest.mark.parametrize(
    ("notebook", "rows", "column", "expected"),
    [
        ("spread_by_hour", "timestamp_ns,bid,ask\n0,10,12\n", "median_spread", [2]),
        ("basis", "timestamp_ns,spot,perpetual\n0,100,101\n", "basis_bps", [100]),
        ("funding", "timestamp_ns,funding_rate\n1,0.25\n0,0.5\n", "cumulative_rate", [0.5, 0.75]),
        ("impact_curve", "price,quantity\n101,1\n100,1\n", "impact_bps", [0, 50]),
    ],
)
def test_starter_calculations(
    tmp_path: Path, notebook: str, rows: str, column: str, expected: list[float]
) -> None:
    pytest.importorskip("marimo")
    pytest.importorskip("polars")
    source = next(
        body
        for item in starters.STARTERS.values()
        for name, body in item.notebooks
        if name == notebook
    )
    file = tmp_path / f"starter_{notebook}.py"
    file.write_text(source)
    spec = importlib.util.spec_from_file_location(file.stem, file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    data = tmp_path / "input.csv"
    data.write_text(rows)
    path = SimpleNamespace(value=str(data))
    _, defs = module.app.run(defs={"path": path})
    result = defs[{"spread_by_hour": "by_hour", "impact_curve": "impact"}.get(notebook, notebook)]
    assert result[column].round(6).to_list() == expected


def test_old_cover_files_open_and_new_choices_keep_old_ones(workspace: Path) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    a = projects.initialize(paths, "one")
    editors.notebook(paths, a.id, "book", "jupyter")
    editors.notebook(paths, a.id, "other", "jupyter")
    file = a.directory / covers.FILE
    old = '{\n  "notebooks": {\n    "book.ipynb": "funding"\n  }\n}\n'
    file.write_text(old)
    assert covers.load(a).notebooks == {"book.ipynb": "funding"}
    assert file.read_text() == old
    look = covers.CoverLook(style="rings", colours="rose", seed="other.ipynb", title=True)
    covers.assign(a, "other.ipynb", look)
    covers.assign_style(a, covers.CoverStyle(style="tiles"))
    covers.assign_project(a, covers.CoverLook(style="landscape"))
    saved = covers.load(a)
    # The hand choice is still one word, whatever else was chosen around it.
    assert saved.notebooks == {"book.ipynb": "funding", "other.ipynb": look}
    assert saved.style and saved.style.style == "tiles" and saved.project
    # A renamed or copied notebook keeps the very same picture.
    change(paths, a, "other.ipynb", "rename", name="renamed")
    change(paths, a, "renamed.ipynb", "duplicate", name="copy")
    assert covers.load(a).notebooks["renamed.ipynb"] == look
    assert covers.load(a).notebooks["copy.ipynb"] == look
    # Undoing the project style and cover leaves a file the old reader accepts.
    covers.assign_style(a, None)
    covers.assign_project(a, None)
    for name in ("renamed.ipynb", "copy.ipynb"):
        covers.assign(a, name, None)
    assert file.read_text() == old


def test_your_own_picture_is_stored_and_follows_the_notebook(workspace: Path) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    a = projects.initialize(paths, "one")
    b = projects.initialize(paths, "two")
    editors.notebook(paths, a.id, "book", "jupyter")
    data = b"\x89PNG\r\n\x1a\nsmall"
    name = covers.save_picture(a, data)
    covers.assign(a, "book.ipynb", covers.CoverLook(style="rings", picture=name))
    change(paths, a, "book.ipynb", "move", target=b, name="book")
    assert covers.picture_path(b, name).read_bytes() == data
    for bad in (b"<svg/>", b"\x89PNG\r\n\x1a\n" + bytes(covers.PICTURE_LIMIT)):
        with pytest.raises(FinThesisError):
            covers.save_picture(a, bad)
    for bad_name in ("../covers.py", "x.svg", "0" * 32 + ".png"):
        with pytest.raises(FinThesisError):
            covers.picture_path(a, bad_name)


def test_an_unreadable_covers_file_is_never_replaced(workspace: Path) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    a = projects.initialize(paths, "one")
    editors.notebook(paths, a.id, "book", "jupyter")
    file = a.directory / covers.FILE
    for text in ("not json", '{"notebooks": {"book.ipynb": "later"}}'):
        file.write_text(text)
        with pytest.raises(FinThesisError, match="left as it is"):
            covers.assign(a, "book.ipynb", "gaps")
        with pytest.raises(FinThesisError):
            covers.assign_style(a, covers.CoverStyle(style="tiles"))
        # Renaming still works, and leaves the file alone.
        change(paths, a, "book.ipynb", "duplicate", name="copy" + str(len(text)))
        assert file.read_text() == text
