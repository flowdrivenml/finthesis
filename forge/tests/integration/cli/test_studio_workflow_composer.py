"""Studio-to-workflow bindings use real, disposable registry and project identities."""

import ast
import asyncio
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.lab import editors, projects
from forge.orchestration.registry import begin
from forge.shared.database import connection
from forge.shared.database.migrations import migrate_database
from forge.shared.identity import RunOperation
from forge.startup.context import ApplicationContext, build_context
from forge.studio import imports, lab_profile, marimo_profile, operations
from forge.studio.operation_recipes import TEMPLATES

pytestmark = [pytest.mark.integration, pytest.mark.database, pytest.mark.asyncio]


@pytest.fixture
def context(workspace: Path) -> ApplicationContext:
    return build_context(project_root=workspace, testing=True)


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(operations.router(context))
    app.include_router(imports.router(context))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def save(client: httpx.AsyncClient) -> dict[str, str]:
    text = TEMPLATES["pipeline"]
    body = {"text": text, "version": ""}
    response = (
        (await client.post("/workflows/pipeline/study/save", json=body)).raise_for_status().json()
    )
    return dict(name="study", family="pipeline", version=response["version"])


async def test_archive_review_and_restore(client: httpx.AsyncClient) -> None:
    saved = await save(client)
    url = "/recipe-library/revise"
    (
        await client.post(url, json=saved | {"action": "duplicate", "destination": "replica"})
    ).raise_for_status()
    assert (await client.get("/workflows/pipeline/replica")).json()["text"] == TEMPLATES["pipeline"]
    assert (await client.post(url, json=saved | {"action": "review"})).json()[
        "status"
    ] == "ready_to_delete"
    assert (
        await client.post(url, json=saved | {"action": "archive", "version": "0" * 64})
    ).status_code == 409
    (await client.post(url, json=saved | {"action": "archive"})).raise_for_status()
    assert (await client.get("/workflows/pipeline/study")).status_code == 404
    (entry,) = (await client.get("/recipe-library/archives/pipeline")).json()
    (
        await client.post("/recipe-library/restore", json={"family": "pipeline", **entry})
    ).raise_for_status()
    assert (await client.get("/workflows/pipeline/study")).json()["version"] == saved["version"]


async def test_cross_market_selection(client: httpx.AsyncClient) -> None:
    url = "/composer/requests"
    text = TEMPLATES["pipeline"]
    request = tomllib.loads(text)["requests"][0]
    extra = {
        **request,
        "exchange": "binance",
        "scope": {"kind": "instrument", "identifier": "ETHUSDT"},
    }
    payload = dict(family="pipeline", text=text, action="add", requests=[request, extra, extra])
    response = (await client.post(url, json=payload)).raise_for_status().json()
    assert tomllib.loads(response["text"])["requests"] == [request, extra]
    (await client.post(url, json=payload | {"action": "replace"})).raise_for_status()
    response = (
        (
            await client.post(
                url, json={**response, "family": "pipeline", "action": "remove", "index": 0}
            )
        )
        .raise_for_status()
        .json()
    )
    assert tomllib.loads(response["text"])["requests"] == [extra]
    response = (
        (
            await client.post(
                "/composer/references",
                json={
                    **response,
                    "family": "pipeline",
                    "mode": "manual",
                    "streams": ["s1"],
                    "publication": "9007199254740993",
                    "target": "USD",
                },
            )
        )
        .raise_for_status()
        .json()
    )
    assert (
        tomllib.loads(response["text"])["convert"]["reference_publication_id"] == 9007199254740993
    )
    assert (
        await client.post(
            "/composer/requests", json=dict(family="pipeline", text=text, action="remove", index=0)
        )
    ).status_code == 422


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
async def test_reproduction(
    client: httpx.AsyncClient, context: ApplicationContext, editor: str
) -> None:
    saved = {**await save(client), "options": {"action": "run"}}
    preview = (await client.post("/recipe-library/python", json=saved)).raise_for_status().json()
    # The default export loads the saved recipe and checks its revision.
    assert preview["mode"] == "reference" and preview["sha256"] in preview["code"]
    snapshot = (
        (await client.post("/recipe-library/python", json={**saved, "mode": "snapshot"}))
        .raise_for_status()
        .json()
    )
    code = preview["code"]
    for exported in (code, snapshot["code"]):
        assert "recipe.run(" not in exported and preview["registry"] in exported
    # A self-contained export carries the exact saved recipe.
    assert any(
        isinstance(node, ast.Constant) and node.value == TEMPLATES["pipeline"]
        for node in ast.walk(ast.parse(snapshot["code"]))
    )
    project = projects.initialize(context.paths, "liquidity")
    body = {
        **saved,
        "project": project.id,
        "editor": editor,
        "notebook": "study",
        "registry": preview["registry"],
    }
    url = "/recipe-library/notebook"
    assert (await client.post(url, json={**body, "registry": "wrong"})).status_code == 409
    created = (await client.post(url, json=body)).raise_for_status().json()["notebook"]
    content = (project.directory / created).read_text()
    assert Path(created).name in editors.notebooks(project)
    if editor == "marimo":
        ast.parse(content)
        assert content.index("consumed[0] = execute.value") < content.index("await recipe.run()")
    else:
        cells = json.loads(content)["cells"]
        assert cells[1]["source"] == code
        assert "# result = await recipe.run()" in cells[-1]["source"]
    assert (await client.post(url, json=body)).status_code == 409
    assert (await client.get("/runs")).json()["runs"] == []


async def test_approved_recordings(
    client: httpx.AsyncClient, context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = context.paths.root / "exchange"
    directory.mkdir()
    path = directory / "ticks.csv"
    path.write_text("price,size\n100.01,2\n")
    (directory / "alias.csv").symlink_to(path)
    monkeypatch.setenv("FINTHESIS_RECORDING_ROOTS", str(directory))
    choices = (await client.get("/imports/sources")).json()["folders"]
    key = next(key for key in choices if key != "inbox")
    response = (
        (await client.get("/imports/sources", params={"folder": key})).raise_for_status().json()
    )
    (recording,) = response["recordings"]
    body = {"folder": key, "file": recording["key"], "header": True}
    url = "/imports/sample"
    assert "100.01" in (await client.post(url, json=body)).raise_for_status().text
    path.write_text("other")
    assert (await client.post(url, json=body)).status_code == 409
    assert (
        await client.get("/imports/sources", params={"folder": str(directory)})
    ).status_code == 409


@pytest.mark.parametrize(
    ("family", "folder", "filename"),
    [
        ("normalize", "normalize-" + "a" * 20, "normalize-batch.json"),
        ("merge", "merge-prepare-123", "merge-job.json"),
        ("convert", "convert-prepare-" + "a" * 32, "convert.json"),
    ],
)
async def test_prepared_run_pins_evidence(
    context: ApplicationContext, client: httpx.AsyncClient, family: str, folder: str, filename: str
) -> None:
    path = context.paths.runs_dir / folder / filename
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    run = await begin(context.paths, RunOperation(family), "prepare", recipe="example")
    evidence: dict[str, Any] = {
        "status": "prepared",
        "batch_path" if family == "normalize" else "job_path": str(path),
    }
    await run.finish(evidence)
    payload = dict(family=family, action="execute", reference=run.id)
    review = (await client.post("/workflows/review", json=payload)).raise_for_status().json()
    path.write_text('{"changed":true}')
    assert (
        await client.post("/workflows/confirm", json={"review": review["review"]})
    ).status_code == 409


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
async def test_generated_validation_is_executable(
    client: httpx.AsyncClient,
    context: ApplicationContext,
    editor: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("marimo" if editor == "marimo" else "nbclient")
    saved = await save(client)

    # The kernel is a separate process, so place the disposable SQLite file
    # at its usual location inside the temporary checkout for both callers.
    def test_directory(root: Path | None) -> Path:
        return context.paths.root / "data/database"

    monkeypatch.setattr(connection, "registry_directory", test_directory)
    await asyncio.to_thread(migrate_database, project_root=context.paths.root, testing=True)
    project = projects.initialize(context.paths, "review")
    data = {**saved, "options": {"action": "validate"}}
    preview = (await client.post("/recipe-library/python", json=data)).raise_for_status().json()
    assert preview["plan"] == "recipe.validate()" and preview["run"] == ""
    identity = preview["registry"]
    body = {
        **data,
        "editor": editor,
        "notebook": "review",
        "project": project.id,
        "registry": identity,
    }
    created = (await client.post("/recipe-library/notebook", json=body)).raise_for_status().json()
    path = project.directory / created["notebook"]
    text = path.read_text()
    assert "recipe.run(" not in text and "recipe.plan(" not in text
    directory = context.paths.root / "private" / "runtime"
    directory.mkdir(parents=True)
    if editor == "marimo":
        env = marimo_profile.configure(context, project, identity, directory)
        program = """
import sys, runpy
from types import SimpleNamespace
app=runpy.run_path(sys.argv[1])["app"]
_, initial=app.run()
assert "result" not in initial
controls={"review":SimpleNamespace(value=1),"reviewed":[0]}
_, reviewed=app.run(defs=controls)
assert reviewed["result"].status=="valid"
_, repeated=app.run(defs=controls)
assert "result" not in repeated
"""
    else:
        env = lab_profile.environment(context, project, identity, directory)
        program = """
import sys, nbformat
from nbclient.client import execute
book = nbformat.read(sys.argv[1], as_version=4)
nbformat.validate(book)
book.cells.append(nbformat.v4.new_code_cell("assert result.status == 'valid'"))
execute(book,kernel_name="finthesis-research",timeout=30)
"""
    env["HOME"] = str(context.paths.root)
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", program, str(path)],
        cwd=project.directory,
        env=env,
        check=True,
        timeout=60,
    )
    assert (await client.get("/runs")).json()["runs"] == []


async def test_requested_actions_are_preserved(client: httpx.AsyncClient) -> None:
    saved = await save(client)
    for options, plan, run in (
        ({"action": "validate"}, "recipe.validate()", ""),
        ({"action": "plan"}, "recipe.plan()", ""),
        (
            {"action": "run", "stop_after_prepare": True},
            "recipe.plan()",
            'recipe.run(stop_after="normalize.prepare")',
        ),
    ):
        result = (
            (await client.post("/recipe-library/python", json={**saved, "options": options}))
            .raise_for_status()
            .json()
        )
        assert (result["plan"], result["run"]) == (plan, run)
    assert (
        await client.post(
            "/recipe-library/python",
            json={**saved, "options": {"action": "validate", "stop_after_prepare": True}},
        )
    ).status_code == 422


async def test_marimo_workflow_consumes_each_click_once(tmp_path: Path) -> None:
    pytest.importorskip("marimo")
    from forge.studio.workflow_export import marimo

    path = tmp_path / "workflow.py"
    path.write_text(marimo("ft = None\nrecipe = None", "recipe.plan()", "recipe.run()"))
    script = """
import runpy, sys
from types import SimpleNamespace
app = runpy.run_path(sys.argv[1])["app"]

class Recipe:
    name = "test"
    calls = 0

    async def run(self):
        self.calls += 1
        return self.calls

recipe = Recipe()
plan = SimpleNamespace(status="blocked", blockers=())
config = dict(ft=None, recipe=recipe, plan=plan)
_, blocked = app.run(defs=config)
assert "execute" not in blocked and recipe.calls == 0
plan.status = "planned"
_, initial = app.run(defs=config)
assert initial["execute"].value == 0 and recipe.calls == 0
controls = dict(execute=SimpleNamespace(value=1), consumed=[0])
for clicks, expected in ((1,1),(1,1),(3,2),(3,2)):
    controls["execute"].value = clicks
    app.run(defs={**config, **controls})
    assert recipe.calls == expected
"""
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", script, str(path)],
        cwd=tmp_path,
        check=True,
        timeout=60,
    )


async def test_manual_preparation_managed_outputs(client: httpx.AsyncClient) -> None:
    text = """
version=1
job_id=9007199254740993
dataset_id=12
content_type="trades"
[[inputs]]
archive_id=4
instrument_id=7
task_id=5
"""
    form = (
        (
            await client.post(
                "/workflows/form", json={"text": text, "changes": {"inputs.1.task_id": "9"}}
            )
        )
        .raise_for_status()
        .json()
    )
    document = tomllib.loads(form["text"])
    assert document["job_id"] == 9007199254740993
    assert document["inputs"][0]["task_id"] == 9
    url = "/workflows/normalize/manual/save"
    version = (
        (await client.post(url, json={"text": form["text"], "version": ""}))
        .raise_for_status()
        .json()["version"]
    )
    paths = '\n[output]\nstaging_path="/tmp/staging"\ndataset_path="/tmp/final"\n'
    assert (
        await client.post(url, json={"text": text + paths, "version": version})
    ).status_code == 422


async def test_large_recipe_preview_matches_the_saved_file(client: httpx.AsyncClient) -> None:
    head = "version = 2\n[interval]\nstart = 2026-09-01T00:00:00Z\nend = 2026-09-02T00:00:00Z\n"
    text = head + "".join(
        f'[[requests]]\nexchange = "{exchange}"\ninstrument_type = "perpetual"\n'
        f'market_category = "linear"\ndata_type = "{data_type}"\n'
        f'scope = {{ kind = "instrument", identifier = "C{i}USDT" }}\n'
        for i in range(20)
        for exchange in ("bybit" if i % 2 else "gateio",)
        for data_type in ("trades", "order_book_l2")
    )
    saved = await client.post("/workflows/pipeline/large/save", json={"text": text, "version": ""})
    assert saved.status_code == 200, saved.text
    stored = (await client.get("/workflows/pipeline/large")).json()["text"]
    shown = (
        (await client.post("/workflows/form", json={"text": stored, "changes": {}}))
        .raise_for_status()
        .json()["requests"]
    )
    assert [(r["identifier"], r["exchange"], r["data_type"]) for r in shown] == [
        (r["scope"]["identifier"], r["exchange"], r["data_type"])
        for r in tomllib.loads(stored)["requests"]
    ]
    assert len(shown) == 40
