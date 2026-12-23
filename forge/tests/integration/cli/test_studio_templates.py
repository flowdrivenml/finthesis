"""Trusted local gallery routes, editable copies and static notebook imports."""

import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from forge.cli.main import main
from forge.lab import Research, editors, projects
from forge.lab.projects import gallery, templates
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
async def test_gallery_lifecycle(tmp_path: Path, editor: editors.Editor) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("nbformat")
    from fastapi import FastAPI

    from forge.studio import research
    from forge.studio.templates import router

    root = tmp_path / "checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    ctx = build_context(project_root=root, testing=True)
    app = FastAPI()
    app.include_router(router(ctx))
    app.include_router(research.router(ctx))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        project = projects.initialize(ctx.paths, "liquidity")

        async def catalogue():
            return (
                (await client.get("/templates", params={"project": project.id, "editor": editor}))
                .raise_for_status()
                .json()
            )

        builtin = await catalogue()
        assert all(t["scope"] == "builtin" for t in builtin)
        for t in builtin:
            args = dict(
                project=project.id,
                editor=editor,
                name=t["name"],
                reference=t["reference"],
                fingerprint=t["fingerprint"],
            )
            assert (await client.post("/templates/preview", json=args)).raise_for_status().json()
        fields = dict(
            project=project.id,
            name="sample",
            editor=editor,
            description="Review order size",
            tags="depth",
            preferred_environment="standard",
        )
        draft = (await client.post("/templates/drafts", json=fields)).raise_for_status().json()
        assert await catalogue() == builtin
        assert (await client.get("/templates/drafts", params={"project": project.id})).json() == [
            draft
        ]
        original = project.directory / draft["notebook"]
        old = original.read_bytes()
        review = (await client.post("/templates/review", json=draft)).raise_for_status().json()
        assert project.id not in review["source"]
        assert (
            await client.post("/templates/publish", json={**draft, "confirm": review["digest"]})
        ).is_success
        assert original.read_bytes() == old
        assert (await client.get("/templates/drafts", params={"project": project.id})).json() == []
        saved = (await catalogue())[-1]
        assert saved["scope"] == "workspace" and saved["tags"] == "depth"
        notebook = editors.notebook(ctx.paths, project.id, "mine", editor, saved["reference"])
        first = notebook.read_bytes()
        change = {
            **fields,
            "edit": True,
            "fingerprint": saved["fingerprint"],
            "reference": saved["reference"],
        }
        editing = (await client.post("/templates/drafts", json=change)).raise_for_status().json()
        path = project.directory / editing["notebook"]
        text = path.read_text()
        changed = (
            text.replace("Research notebook", "new title")
            .replace("Blank notebook", "new title")
            .replace("Blank research notebook", "new title")
            .replace("Describe your question", "new title")
            .replace("def _():\n    return", "def _():\n    answer = 42\n    return (answer,)")
            .replace("import marimo as mo\n", "import marimo as mo\n\n    answer = 42\n")
        )
        assert text != changed
        path.write_text(changed)
        updated = (await client.post("/templates/review", json=editing)).raise_for_status().json()
        assert (
            await client.post("/templates/publish", json={**editing, "confirm": updated["digest"]})
        ).is_success
        assert notebook.read_bytes() == first
        change["fingerprint"] = (await catalogue())[-1]["fingerprint"]
        assert change["fingerprint"] != saved["fingerprint"]
        assert (
            await client.post("/templates/change", json={**change, "rename": "final"})
        ).is_success
        last = (await catalogue())[-1]
        assert last["name"] == "final"
        assert (
            await client.post(
                "/templates/change",
                json={
                    **change,
                    "name": "final",
                    "delete": True,
                    "fingerprint": last["fingerprint"],
                    "reference": last["reference"],
                },
            )
        ).is_success
        assert await catalogue() == builtin and notebook.read_bytes() == first


@pytest.mark.asyncio
async def test_preview_compatibility_details_and_preferences(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("marimo")
    from fastapi import FastAPI

    from forge.studio import template_preferences
    from forge.studio.templates import router

    monkeypatch.setenv("HOME", str(workspace / "home"))
    ctx = build_context(project_root=workspace, testing=True)
    app = FastAPI()
    app.include_router(router(ctx))
    app.include_router(template_preferences.router(ctx))
    library = workspace / "research/templates/notebooks"
    library.mkdir(parents=True)
    marker = workspace / "executed"
    source = (
        "import marimo\napp = marimo.App()\n\n@app.cell\ndef _():\n"
        "    import not_installed_anywhere\n    import sklearn\n"
        f"    open({str(marker)!r}, 'w')\n    return\n"
    )
    (library / "loose.py").write_text(source)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def catalogue():
            found = (await client.get("/templates")).raise_for_status().json()
            return {(t["editor"], t["name"]): t for t in found}

        items = await catalogue()
        titles = [(t["editor"], t["title"]) for t in items.values()]
        assert len(titles) == len(set(titles))
        item = items["marimo", "loose"]
        fields = {key: item[key] for key in ("name", "editor", "reference", "fingerprint")} | {
            "scope": "workspace"
        }
        shown = (await client.post("/templates/notebook", json=fields)).raise_for_status().json()
        assert shown["source"] == source and len(shown["cells"]) == 1

        checked = (
            (await client.post("/templates/compatibility", json=fields)).raise_for_status().json()
        )
        rows = {d["name"]: d for d in checked["dependencies"]}
        assert rows["scikit-learn"]["module"] == "sklearn"
        assert rows["not_installed_anywhere"]["status"] == "unknown"
        assert not rows["not_installed_anywhere"]["installed"]

        described = {
            **fields,
            "edit": True,
            "metadata": True,
            "description": "Repeatable checks",
            "category": "integrity",
        }
        (await client.post("/templates/change", json=described)).raise_for_status()
        saved = (await catalogue())["marimo", "loose"]
        assert (saved["description"], saved["category"]) == ("Repeatable checks", "integrity")
        assert saved["fingerprint"] != item["fingerprint"]
        with pytest.raises(FinThesisError):  # The first fingerprint is now stale.
            await client.post("/templates/change", json=described)
        # Editing details packages a loose file and keeps the original in history.
        (packaged,) = library.glob("loose-*/files/source.py")
        (archived,) = (library.parent / ".template-history").iterdir()
        assert packaged.read_text() == archived.read_text() == source
        assert not marker.exists()

        path = "/template-preferences"
        key = "marimo:" + saved["reference"]
        await client.post(path, json={"template": key, "favorite": True})
        for number in range(14):
            await client.post(path, json={"template": f"{key}-{number}", "used": True})
        kept = (await client.get(path)).json()
        assert kept["favorites"] == [key] and len(kept["recent"]) == 12
        assert kept["recent"][0] == f"{key}-13"
        cleared = (await client.post(path, json={"clear_recent": True})).json()
        assert cleared == {"favorites": [key], "recent": []}


def test_native_import_does_not_execute(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = ProjectPaths.resolve(root=workspace)
    p = projects.initialize(paths, "native")
    source = workspace / "draft.py"
    source.write_text(
        "import marimo\napp=marimo.App()\n\n@app.cell\ndef _():\n    # retain me\n    raise AssertionError()\n"
    )
    base = ["--project-root", str(workspace), "--json", "template"]
    assert main([*base, "create", "brief", "--from", str(source)]) == 0
    assert main([*base, "validate", "brief", "--editor", "marimo"]) == 0
    assert "workspace:research/notebooks/brief@1.0.0" in capsys.readouterr().out
    output = editors.notebook(paths, p.id, "review", "marimo", "brief")
    assert output.read_text() == source.read_text()
    for snippet in [
        "print('ordinary script')",
        "import marimo\napp=marimo.App()\n",
        source.read_text() + "\napi_key='no'\n",
        source.read_text() + "\noutput='/home/foo/data'\n",
    ]:
        source.write_text(snippet)
        with pytest.raises(FinThesisError):
            templates.create(paths, None, "broken", source)


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_explicit_rebinding_and_stale_review(workspace: Path, editor: editors.Editor) -> None:
    pytest.importorskip("nbformat")
    paths = ProjectPaths.resolve(root=workspace)
    a = projects.initialize(paths, "one")
    b = projects.initialize(paths, "two")
    args = (paths, a.id, "bound", "exploration", dict[str, object]())
    plan = templates.generate(*args, editor=editor, selection="unique-reviewed-data")
    original = templates.generate(
        *args, plan.preview, editor=editor, selection="unique-reviewed-data"
    ).notebook
    raw = original.read_bytes()
    options = gallery.GallerySubmission(
        name="copy", editor=editor, project=UUID(a.id), notebook="notebooks/" + original.name
    )
    with pytest.raises(FinThesisError):
        gallery.publish(paths, options)
    options.rebind = True
    modified = raw.decode()
    if editor == "marimo":
        modified = modified.replace(
            "return research_inputs, research_project",
            "code = 1\n    return research_inputs, research_project",
        )
    else:
        doc = json.loads(raw)
        doc["cells"][0]["source"] += "code = 1\n"
        modified = json.dumps(doc)
    with pytest.raises(FinThesisError):
        gallery.publish(paths, options.model_copy(update={"notebook": "", "upload": modified}))
    saved = gallery.publish(paths, options)
    assert a.id not in saved.source and "unique-reviewed-data" not in saved.source
    options.confirm = saved.digest
    options.description = "modified"
    with pytest.raises(FinThesisError, match="changed"):
        gallery.publish(paths, options)
    options.description = ""
    gallery.publish(paths, options)
    assert original.read_bytes() == raw
    args = (paths, b.id, "analysis", "workspace:copy", dict[str, object]())
    first = templates.generate(*args, editor=editor, selection="new-reviewed-data")
    new = templates.generate(
        *args, first.preview, editor=editor, selection="new-reviewed-data"
    ).notebook
    assert "new-reviewed-data" in new.read_text() and "unique-reviewed-data" not in new.read_text()
    if editor == "marimo":
        assert "new-reviewed-data" in new.read_text()
    else:
        doc = json.loads(new.read_text())
        assert len([c for c in doc["cells"] if c["id"] == "forge-data"]) == 1


@pytest.mark.parametrize("editor", ["marimo", "jupyter"])
def test_opt_in_scalar_literals(workspace: Path, editor: editors.Editor) -> None:
    pytest.importorskip("nbformat")
    paths = ProjectPaths.resolve(root=workspace)
    p = projects.initialize(paths, "native")
    body = "import marimo\napp=marimo.App()\n\n@app.cell\ndef _():\n    window = 3  # keep me\n    return (window,)\n"
    if editor == "jupyter":
        doc = json.loads(templates.inventory(paths, None)[0].source)
        doc["cells"][1]["source"] = "window = 3  # keep me\n"
        doc["cells"][1]["outputs"] = [
            {"name": "stdout", "output_type": "stream", "text": "old-output"}
        ]
        body = json.dumps(doc)
    request = gallery.GallerySubmission(
        editor=editor, name="bars", upload=body, parameterize=["window"]
    )
    saved = gallery.publish(paths, request)
    assert saved.candidates == saved.parameters == ["window"]
    assert "old-output" not in saved.source
    request.confirm = saved.digest
    gallery.publish(paths, request)
    target = editors.notebook(
        paths, p.id, "sample", editor, "workspace:bars", parameters={"window": 10}
    )
    assert "window = 10  # keep me" in target.read_text()
    if editor == "jupyter":
        assert json.loads(target.read_text())["metadata"]["finthesis"]["parameters"] == {
            "window": 10
        }
    else:
        assert target.read_text().count("window = ") == 1
    with pytest.raises(FinThesisError, match="integer"):
        editors.notebook(
            paths, p.id, "invalid", editor, "workspace:bars", parameters={"window": "15"}
        )


def test_cross_exchange_uses_public_stream_membership(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runpy
    from decimal import Decimal
    from unittest.mock import Mock

    pytest.importorskip("marimo")
    pytest.importorskip("altair")
    pl = pytest.importorskip("polars")
    paths = ProjectPaths.resolve(root=workspace)
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    project = projects.initialize(paths, "compare")
    path = editors.notebook(paths, project.id, "compare", "marimo", "cross-exchange")
    app = runpy.run_path(str(path))["app"]
    sources: list[Mock] = []
    for ident, exchange in enumerate(("bybit", "binance"), 1):
        source = Mock()
        source.membership = {"base_asset": "BTC", "quote_asset": "USDT", "exchange": exchange}
        source.request.kind = "trades"
        source.request.stream_id = exchange + ".trades"
        source.request.time_field = "event_timestamp_ns"
        source.head.return_value = pl.DataFrame(
            {
                "event_timestamp_ns": [220, 210],
                "instrument_id": [ident, ident],
                "price": [Decimal("9.38"), Decimal("9.30")],
            }
        )
        sources.append(source)
    _, state = app.run(
        defs={
            "Research": Research,
            "research_project": Research.open(project.id),
            "research_inputs": (tuple(sources),),
        }
    )
    frame = state["prices_by_second"]
    assert sorted(frame["venue"].to_list()) == ["binance", "bybit"]
    assert frame["quote"].to_list() == ["USDT"] * 2
    assert frame["price"].to_list() == ["9.38"] * 2


@pytest.mark.asyncio
async def test_dataset_inspection_explicit_local_selection(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import runpy
    from types import SimpleNamespace

    from forge.shared.database.connection import selected_registry_id
    from forge.tests.integration.inspection_fixture import starter

    pytest.importorskip("marimo")
    pytest.importorskip("altair")
    pytest.importorskip("pyarrow")
    pytest.importorskip("polars")
    paths = ProjectPaths.resolve(root=workspace)
    p = projects.initialize(paths, "inspect")
    publication_id = await starter(paths)
    monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(workspace))
    monkeypatch.setenv("FINTHESIS_RESEARCH_PROJECT", p.id)
    monkeypatch.setenv(
        "FINTHESIS_RESEARCH_REGISTRY", "testing:" + await selected_registry_id(workspace)
    )
    monkeypatch.setenv("FINTHESIS_RESEARCH_DATA_ROOT", str(paths.data_root))
    path = editors.notebook(paths, p.id, "inspect", "marimo", "dataset-inspection")
    app = runpy.run_path(str(path))["app"]
    _, state = await asyncio.to_thread(app.run, defs={"discover": SimpleNamespace(value=1)})
    assert str(publication_id) in state["publication"].options
    _, state = await asyncio.to_thread(
        app.run,
        defs={
            "discover": SimpleNamespace(value=1),
            "publication": SimpleNamespace(value=str(publication_id)),
        },
    )
    assert state["research_project"].project.id == p.id
