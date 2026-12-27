"""HTTP requests through real SQLite, Parquet, and reviewed notebook services."""

from pathlib import Path

import httpx
import pytest

from forge.startup.context import build_context
from forge.tests.integration.inspection_fixture import starter

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.fixture
def client(tmp_path: Path) -> httpx.AsyncClient:
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from forge.studio import research
    from forge.studio.datasets import router

    root = tmp_path / "alternate checkout"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge/pyproject.toml").touch()
    context = build_context(project_root=root, testing=True)
    app = FastAPI()
    app.include_router(router(context))
    app.include_router(research.router(context))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_exact_stream(client: httpx.AsyncClient, tmp_path: Path) -> None:
    async with client:
        assert (await client.get("/datasets")).json() == {"rows": [], "more": False}
        await starter(
            build_context(project_root=tmp_path / "alternate checkout", testing=True).paths
        )
        row = (await client.get("/datasets")).raise_for_status().json()["rows"][0]
        assert row["publication"] == "1" and row["synthetic"]
        assert (await client.post("/datasets/synthetic")).status_code == 405
        assert (
            await starter(
                build_context(project_root=tmp_path / "alternate checkout", testing=True).paths
            )
            == 1
        )
        detail = (await client.get("/datasets/" + row["key"])).raise_for_status().json()
        assert len(detail["streams"]) == 2 and detail["lineage"] and detail["partitions"]
        trade = next(s for s in detail["streams"] if s["kind"] == "trades")
        assert trade["instrument_id"] == "9007199254741002"
        request = {
            "key": row["key"],
            "stream": trade["key"],
            "start": "1793059200000000001",
            "end": "1793059200000000002",
        }
        sample = (await client.post("/previews/rows", json=request)).raise_for_status().json()
        assert not sample["limited"] and sample["schema"]
        (record,) = sample["rows"]
        assert record["event_timestamp_ns"] == request["start"]
        assert "3456.1234567890123456789012345678" in record["trade"]
        assert (await client.get("/datasets?exchange=binance&kind=depth")).json()["rows"] == []
        assert len((await client.get("/datasets?symbol=ETHUSDT&kind=trade")).json()["rows"]) == 1
        # What a data source page asks for: search narrows the pages first.
        for exchange, expected in (("binance", 1), ("okx", 1), ("kraken", 0)):
            found = await client.get(f"/datasets?exchange={exchange}&search={exchange}")
            assert len(found.json()["rows"]) == expected, exchange
        assert (
            await client.post("/previews/rows", json=request | {"stream": "0" * 64})
        ).status_code == 409
        assert (await client.post("/previews/rows", json=request | {"start": 1})).status_code == 422
        assert (
            await client.post("/previews/rows", json=request | {"action": "delete"})
        ).status_code == 422
        assert (await client.get("/datasets/summary")).is_success


@pytest.mark.asyncio
async def test_review_and_confirm_once(
    client: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import json

    from forge.lab import handoff

    async with client:
        root = tmp_path / "alternate checkout"
        monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(root))
        await starter(
            build_context(project_root=tmp_path / "alternate checkout", testing=True).paths
        )
        row = (await client.get("/datasets")).raise_for_status().json()["rows"][0]
        detail = (await client.get("/datasets/" + row["key"])).raise_for_status().json()
        trade = next(s for s in detail["streams"] if s["kind"] == "trades")
        project = (
            (await client.post("/projects", json={"name": "liquidity"})).raise_for_status().json()
        )
        templates = (
            (await client.get(f"/projects/{project['id']}/templates?editor=jupyter"))
            .raise_for_status()
            .json()
        )
        request = {
            "key": row["key"],
            "stream": trade["key"],
            "start": "1793059200000000001",
            "end": "1793059200000000002",
            "project": project["id"],
            "template": templates[0]["reference"],
            "name": "flow",
            "editor": "jupyter",
        }
        endpoint = "/research/selections/"
        preview = (await client.post(endpoint + "preview", json=request)).raise_for_status().json()
        assert "FinThesis instrument #9007199254741002" in preview["inputs"][0]
        notebook = root / preview["destination"]
        assert not notebook.exists()
        assert (
            await client.post(endpoint + "preview", json=request | {"name": "../escape"})
        ).status_code == 422
        review = request | {"digest": preview["digest"]}
        assert (
            await client.post(endpoint + "confirm", json=review | {"end": None})
        ).status_code == 409
        assert not notebook.exists()
        pair = await asyncio.gather(
            *(client.post(endpoint + "confirm", json=review) for _ in range(2))
        )
        assert sorted(r.status_code for r in pair) == [200, 409]
        opened = next(r.json() for r in pair if r.status_code == 200)
        assert opened == preview and opened["notebook"] == "notebooks/flow.ipynb"
        inspected = (
            (await client.get(f"/projects/{project['id']}/notebook?file=flow.ipynb"))
            .raise_for_status()
            .json()
        )
        assert inspected["project_bound"] and opened["inputs"][0] in inspected["inputs"][0]
        before = notebook.read_bytes()
        assert str(root).encode() not in before
        assert (await client.post(endpoint + "confirm", json=review)).status_code == 409
        assert before == notebook.read_bytes()
        assert (await client.get("/projects")).json()[0]["notebooks"] == ["notebooks/flow.ipynb"]
        doc = json.loads(before)
        assert all(cell.get("execution_count") is None for cell in doc["cells"])
        import ast

        cell = doc["cells"][0]
        assert cell["id"] == "forge-data"
        (call,) = [
            node for node in ast.walk(ast.parse(cell["source"])) if isinstance(node, ast.Call)
        ]
        payload = ast.literal_eval(call.args[0])
        reopened, groups = await handoff.reopen(payload)
        assert reopened.project.id == project["id"]
        selected = groups[0][0]
        assert (
            selected.request.start == 1793059200000000001
            and selected.request.end == 1793059200000000002
        )
        assert selected.head(5, columns=["instrument_id"]).to_dicts() == [
            {"instrument_id": 9007199254741002}
        ]


@pytest.mark.asyncio
async def test_filters_and_stale_membership(client: httpx.AsyncClient, tmp_path: Path) -> None:
    async with client:
        await starter(
            build_context(project_root=tmp_path / "alternate checkout", testing=True).paths
        )
        row = (await client.get("/datasets")).raise_for_status().json()["rows"][0]
        current = (await client.get("/datasets")).json()["rows"]
        assert current == [row]
        assert (await client.get("/datasets?start=5&end=4")).status_code == 422
        assert (await client.get("/datasets?kind=depth&end=1793059200000000002")).json()[
            "rows"
        ] == []
        assert (
            await client.get(
                "/datasets?kind=depth&market_category=linear&instrument_type=perpetual"
            )
        ).json()["rows"] == [row]
        url = "/datasets/" + row["key"]
        stream = (await client.get(url)).json()["streams"][0]
        import asyncio

        (manifest,) = await asyncio.to_thread(
            lambda: list(
                tmp_path.glob(
                    "alternate checkout/data/synthetic/*/datasets/merged/501/manifest.json"
                )
            )
        )
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        assert (await client.get(url)).json()["reason"]
        assert (
            await client.post("/previews/rows", json={"key": row["key"], "stream": stream["key"]})
        ).status_code == 409


@pytest.mark.asyncio
async def test_marimo_gallery(
    client: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import runpy
    import subprocess
    import sys

    pytest.importorskip("marimo")
    async with client:
        root = tmp_path / "alternate checkout"
        monkeypatch.setenv("FINTHESIS_PROJECT_ROOT", str(root))
        project = (
            (await client.post("/projects", json={"name": "gallery"})).raise_for_status().json()
        )
        base = f"/projects/{project['id']}"
        blank = (
            (await client.post(base + "/notebooks", json={"name": "notes"}))
            .raise_for_status()
            .json()
        )
        assert blank == {"editor": "marimo", "notebook": "notebooks/notes.py"}
        directory = root / "research/gallery/notebooks"
        (directory / "ordinary.py").write_text("import marimo\nraise AssertionError()\n")
        (directory / "invalid.py").write_text("import marimo\napp = marimo.App(\n")
        (directory / "alias.py").symlink_to(directory / "notes.py")
        assert (await client.get("/projects")).json()[0]["notebooks"] == ["notebooks/notes.py"]
        assert (await client.post(base + "/notebooks", json={"name": "notes"})).status_code == 409
        await starter(
            build_context(project_root=tmp_path / "alternate checkout", testing=True).paths
        )
        row = (await client.get("/datasets")).raise_for_status().json()["rows"][0]
        detail = (await client.get("/datasets/" + row["key"])).raise_for_status().json()
        streams = [s["key"] for s in detail["streams"]]
        templates = (await client.get(base + "/templates")).raise_for_status().json()
        assert len(templates) == 13
        endpoint = "/research/selections/"
        files = [directory / "notes.py"]
        for item in templates:
            name = item["reference"].split("/")[-1].split("@")[0]
            request = {
                "key": row["key"],
                "stream": streams[0],
                "additional_streams": streams[1:],
                "start": "1793059200000000001",
                "end": "1793059200000000003",
                "project": project["id"],
                "template": item["reference"],
                "name": name,
            }
            preview = (
                (await client.post(endpoint + "preview", json=request)).raise_for_status().json()
            )
            assert preview["editor"] == "marimo" and len(preview["inputs"]) == 2
            review = request | {"digest": preview["digest"]}
            if name == "exploration":
                for changes in ({"editor": "jupyter"}, {"additional_streams": list[str]()}):
                    assert (
                        await client.post(endpoint + "confirm", json=review | changes)
                    ).status_code == 409
            published = (
                (await client.post(endpoint + "confirm", json=review)).raise_for_status().json()
            )
            path = root / published["destination"]
            files.append(path)
            assert path == directory / f"{name}.py"
            assert str(root) not in path.read_text()
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-m", "marimo", "check", "--strict", *files],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        for path in files:
            app = runpy.run_path(str(path))["app"]
            _, definitions = await asyncio.to_thread(app.run)
            assert definitions["research_project"].project.id == project["id"]
            if path.stem in {"blank", "notes", "optimize", "studies", "pipeline"}:
                continue
            assert len(definitions["research_inputs"]) == 2
            if path.stem == "exploration":
                # The starting notebook samples the first selected stream only.
                first = definitions["research_inputs"][0][0]
                assert definitions["schema"] == first.membership
                assert definitions["sample"]["event_timestamp_ns"].to_list() in (
                    [1793059200000000001],
                    [1793059200000000002],
                )
                continue
            assert sorted(definitions["sample"]["timestamp"].to_list()) == [
                1793059200000000001,
                1793059200000000002,
            ]
            assert definitions["counts"]["len"].sum() == (
                1 if path.stem in {"depth", "trades"} else 2
            )

            if path.stem == "depth":
                from unittest.mock import Mock

                import polars as pl

                # Empty depth events have no levels. Normalized rows have a flat side.
                stream = Mock()
                stream.request.kind = "depth"
                stream.request.stream_id = "book"
                stream.request.time_field = "event_timestamp_ns"
                empty: list[dict[str, str]] = []
                for changes in ([{"side": "bid"}], empty):
                    stream.head.return_value = pl.DataFrame(
                        {
                            "event_timestamp_ns": [1, 2],
                            "instrument_id": [17, 17],
                            "depth": [{"changes": empty}, {"changes": changes}],
                        }
                    )
                    _, sample = await asyncio.to_thread(
                        app.run,
                        defs={
                            "research_project": definitions["research_project"],
                            "research_inputs": ((stream,),),
                        },
                    )
                    assert sample["sample"]["levels"].to_list() == [[], ["bid"] if changes else []]
                    if changes:
                        assert sample["counts"].to_dicts() == [{"group": "bid", "len": 1}]
                    else:
                        assert sample["counts"].is_empty()


@pytest.mark.asyncio
async def test_shared_primary_file_anchor(client: httpx.AsyncClient, tmp_path: Path) -> None:
    from forge.datasets.workspace_inventory import PAGE_SIZE
    from forge.shared.database.connection import database_connection, database_dsn
    from forge.shared.database.sqlite import json_text

    root = tmp_path / "alternate checkout"
    members = [
        dict(
            exchange="bybit",
            instrument_type="spot",
            market_category="spot",
            instrument_id=i,
            symbol=f"SYMBOL{i}",
            kind="trade",
            stream_id=f"trades{i}",
        )
        for i in range(1, PAGE_SIZE + 3)
    ]
    async with database_connection(database_dsn(root)) as connection:
        await connection.execute(
            """INSERT INTO historical_dataset_publications
               (instrument_namespace,engine_dataset_id,operation,storage_root,manifest_path,evidence)
               VALUES ('studio','967','normalize',?,'manifest.json','{}')""",
            (str(tmp_path),),
        )
        await connection.execute(
            """INSERT INTO historical_datasets
               (data_type,start_timestamp_ns,end_timestamp_ns,storage_format,storage_path,
               status,completed_at,operation,storage_root_key,manifest_path,operation_details,
               publication_id,primary_file,file_sha256)
               VALUES ('trade',1,10,'parquet',?,'complete',utc_now(),'normalize',?,'manifest.json',
               ?,1,'shared.parquet',?)""",
            (
                str(tmp_path / "shared.parquet"),
                str(tmp_path),
                json_text({"memberships": members}),
                "a" * 64,
            ),
        )
    async with client:
        page = (
            (await client.get(f"/datasets?stage=Normalized&offset={PAGE_SIZE}"))
            .raise_for_status()
            .json()
        )
        assert len(page["rows"]) == 2 and not page["more"]
        final = page["rows"][-1]
        detail = (await client.get("/datasets/" + final["key"])).raise_for_status().json()
        # Metadata is still addressable even when the physical fixture is absent.
        assert detail["row"] == final and detail["reason"]
        assert (await client.get("/datasets/" + final["key"] + "x")).status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize(("editor", "extension"), [("marimo", ".py"), ("jupyter", ".ipynb")])
async def test_manage_files(
    client: httpx.AsyncClient, tmp_path: Path, editor: str, extension: str
) -> None:
    from forge.lab import editors, projects
    from forge.shared.errors import FinThesisError

    async with client:
        root = tmp_path / "alternate checkout"
        paths = build_context(project_root=root, testing=True).paths
        a, b = [
            (await client.post("/projects", json={"name": name, "description": "Research notes"}))
            .raise_for_status()
            .json()
            for name in ("first", "other")
        ]
        assert a["description"] == "Research notes" and a["environment"] == "standard"
        base = f"/projects/{a['id']}/notebook"
        await client.post(base + "s", json={"name": "one", "editor": editor})
        file = "one" + extension
        source = root / "research/first/notebooks" / file
        original = source.read_bytes()
        inspected = (await client.get(base, params={"file": file})).raise_for_status().json()

        def body(name: str, action: str) -> dict[str, str]:
            return {"action": action, "file": name + extension, "version": inspected["version"]}

        (
            await client.post(base, json=body("one", "duplicate") | {"name": "copy"})
        ).raise_for_status()
        assert source.read_bytes() == original
        copy = source.with_name("copy" + extension)
        assert copy.read_bytes() == original
        with (
            editors.session_lease(
                projects.resolve(paths, a["id"]), file if editor == "marimo" else None
            ),
            pytest.raises(FinThesisError, match="in use"),
        ):
            await client.post(base, json=body("one", "rename") | {"name": "next"})
        (await client.post(base, json=body("one", "rename") | {"name": "next"})).raise_for_status()
        assert not source.exists()
        moved = body("next", "move") | {"target": b["id"], "name": "moved"}
        if inspected["project_bound"]:
            with pytest.raises(FinThesisError, match="pins"):
                await client.post(base, json=moved)
        else:
            (await client.post(base, json=moved)).raise_for_status()
            assert (
                root / "research/other/notebooks" / ("moved" + extension)
            ).read_bytes() == original
        with pytest.raises(FinThesisError, match="Confirm"):
            await client.post(base, json=body("copy", "delete"))
        deletion = body("copy", "delete") | {"confirm": copy.name}
        copy.write_bytes(original + b"\n")
        with pytest.raises(FinThesisError, match="changed"):
            await client.post(base, json=deletion)
        copy.write_bytes(original)
        (await client.post(base, json=deletion)).raise_for_status()
        assert not copy.exists()
