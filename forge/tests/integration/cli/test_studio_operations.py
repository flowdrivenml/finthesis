"""Studio drives real Forge operations without constructing CLI arguments."""

import asyncio
import tomllib
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio

pytest.importorskip("fastapi")
from fastapi import FastAPI

from forge.application.actions import Values
from forge.application.controller import Operation
from forge.application.workflows import Progress
from forge.historical.archives.config import AcquisitionConfig
from forge.historical.archives.progress import ProgressEvent, ProgressState
from forge.orchestration.registry import begin
from forge.shared.identity import RunOperation
from forge.shared.ownership import OwnershipConflictError, WorkspaceOwnership
from forge.startup.context import ApplicationContext, build_context
from forge.studio import operations
from forge.studio.operation_recipes import TEMPLATES

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.fixture
def context(workspace: Path) -> ApplicationContext:
    app = build_context(project_root=workspace, testing=True)
    target = app.paths.pipeline_config_dir
    target.mkdir(parents=True)
    (target / "example.toml").write_text(TEMPLATES["pipeline"])
    return app


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        try:
            yield session
        finally:
            await operations.shutdown()


async def review(client: httpx.AsyncClient, action: str) -> dict[str, str]:
    source = (await client.get("/workflows/pipeline/example")).raise_for_status().json()
    response = await client.post(
        "/workflows/review",
        json={
            "family": "pipeline",
            "reference": "example",
            "version": source["version"],
            "action": action,
        },
    )
    return {"review": response.raise_for_status().json()["review"]}


async def settled(client: httpx.AsyncClient, identifier: str) -> dict[str, Any]:
    async with asyncio.timeout(10):
        while True:
            status = (await client.get("/operations/" + identifier)).raise_for_status().json()
            if not status["active"]:
                return status
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("action", ["validate", "plan"])
@pytest.mark.asyncio
async def test_real_recipe_and_retry(client: httpx.AsyncClient, action: str) -> None:
    confirmation = await review(client, action)
    first, second = await asyncio.gather(
        *(client.post("/workflows/confirm", json=confirmation) for _ in range(2))
    )
    identifier = first.raise_for_status().json()["id"]
    assert second.raise_for_status().json()["id"] == identifier
    result = await settled(client, identifier)
    assert result["state"] in ({"valid"} if action == "validate" else {"planned", "blocked"})
    assert len((await client.get("/operations")).json()["operations"]) == 1
    stream = await client.get(f"/operations/{identifier}/events?after=13")
    assert "id: 14" in stream.text and identifier in stream.text
    assert (await client.get("/runs")).json()["runs"] == []


@pytest.mark.asyncio
async def test_recipe_conflict_and_unsafe_input(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    name = "/workflows/pipeline/example"
    source = (await client.get(name)).json()
    token = await review(client, "run")
    modified = source["text"] + "\n# Changes outside Studio\n"
    target = context.paths.pipeline_config_dir / "example.toml"
    target.write_text(modified)
    assert (await client.post("/workflows/confirm", json=token)).status_code == 409
    assert (await client.post(name + "/save", json=source)).status_code == 409
    assert target.read_text() == modified
    assert (
        await client.post(
            "/workflows/review", json={"family": "pipeline", "action": "run", "reference": "../bad"}
        )
    ).status_code == 422
    assert (
        await client.post(
            "/workflows/review",
            json={"family": "merge", "action": "download", "reference": "example"},
        )
    ).status_code == 422
    assert (
        await client.post(name + "/save", json={"text": "bad", "version": ""})
    ).status_code == 409
    target.with_name("link.toml").symlink_to(target)
    assert (await client.get("/workflows/pipeline/link")).status_code == 409
    target.write_text('password="sensitive"')
    hidden = await client.get(name)
    assert hidden.status_code == 409 and "sensitive" not in hidden.text
    assert (await client.get("/operations")).json()["operations"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", ["cancel", "emergency-stop"])
async def test_cancel_holds_lock_through_cleanup(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch, endpoint: str
) -> None:
    entered = asyncio.Event()
    cleaned = asyncio.Event()

    async def workflow(
        key: str, values: Values, ctx: ApplicationContext, progress: Progress
    ) -> object:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            with pytest.raises(OwnershipConflictError), WorkspaceOwnership(ctx.paths):
                pytest.fail("A second writer entered before cleanup")
            cleaned.set()

    monkeypatch.setattr(operations, "execute", workflow)
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        confirmation = await review(session, "run")
        identifier = (await session.post("/workflows/confirm", json=confirmation)).json()["id"]
        await asyncio.wait_for(entered.wait(), 3)
        assert operations.active()
        await operations.shutdown(replace(context))
        assert operations.active() and not cleaned.is_set()
        another = await review(session, "run")
        assert (await session.post("/workflows/confirm", json=another)).status_code == 409
        cancelled = await session.post(f"/operations/{identifier}/{endpoint}")
        assert cancelled.json()["state"] == "interrupted"
        assert cleaned.is_set()
        with WorkspaceOwnership(context.paths):
            assert not operations.active()


@pytest.mark.asyncio
async def test_registry_evidence(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    item = await begin(context.paths, RunOperation.MERGE, "run", recipe="example")
    await item.finish(
        {
            "status": "failed",
            "execution": "complete",
            "verification": "verified",
            "registration": "failed",
            "error": "token=must-not-leak",
        }
    )
    data = (await client.get("/runs?search=example")).json()
    assert data["runs"][0]["run_id"] == item.id
    for view in ("show", "report", "diagnostics", "logs"):
        response = await client.get(f"/runs/{item.id}?view={view}")
        assert response.status_code == 200
        assert "must-not-leak" not in response.text
    assert (await client.get("/runs/merge-execute-123")).status_code == 404


def test_exact_result_and_redaction(context: ApplicationContext) -> None:
    result = operations.compact(
        {"ns": [1793059200000000001, 1793059200000000002], "api_key": "not for the browser"},
        context,
    )
    assert result == {"ns": ["1793059200000000001", "1793059200000000002"]}


@pytest.mark.asyncio
async def test_custom_acquisition_period_survives_save_reload_and_execution(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = (
        TEMPLATES["acquisition"]
        .replace("2026-09-01T00:00:00Z", "2026-12-01T00:00:00Z")
        .replace("2026-09-02T00:00:00Z", "2026-12-21T00:00:00Z")
    )
    created = (
        (
            await client.post(
                "/workflows/acquisition/bybit_start/save",
                json={"text": original, "version": ""},
            )
        )
        .raise_for_status()
        .json()
    )
    edited = (
        (
            await client.post(
                "/workflows/form",
                json={
                    "text": original,
                    "changes": {
                        "interval.start": "2026-12-20T00:00:00Z",
                        "interval.end": "2026-12-21T00:00:00Z",
                    },
                },
            )
        )
        .raise_for_status()
        .json()
    )
    saved = (
        (
            await client.post(
                "/workflows/acquisition/bybit_start/save",
                json={"text": edited["text"], "version": created["version"]},
            )
        )
        .raise_for_status()
        .json()
    )
    loaded = (await client.get("/workflows/acquisition/bybit_start")).raise_for_status().json()
    recipe = AcquisitionConfig.model_validate(tomllib.loads(loaded["text"]))
    assert recipe.interval.start.isoformat() == "2026-12-20T00:00:00+00:00"
    assert recipe.interval.end.isoformat() == "2026-12-21T00:00:00+00:00"

    def preserve_result(value: object, ctx: ApplicationContext, depth: int = 0) -> object:
        return value

    monkeypatch.setattr(operations, "compact", preserve_result)
    review = (
        (
            await client.post(
                "/workflows/review",
                json={
                    "family": "acquisition",
                    "reference": "bybit_start",
                    "version": saved["version"],
                    "action": "validate",
                },
            )
        )
        .raise_for_status()
        .json()
    )
    operation = (
        (await client.post("/workflows/confirm", json={"review": review["review"]}))
        .raise_for_status()
        .json()
    )
    result = await settled(client, operation["id"])
    assert result["state"] == "valid", result
    interval = result["result"]["configuration"]["interval"]
    assert interval["start"] == "2026-12-20T00:00:00Z"
    assert interval["end"] == "2026-12-21T00:00:00Z"


@pytest.mark.asyncio
async def test_recipe_writes_are_optimistic_under_concurrent_edits(
    client: httpx.AsyncClient,
) -> None:
    source = (await client.get("/workflows/pipeline/example")).raise_for_status().json()
    first = {"text": source["text"] + "\n# first browser\n", "version": source["version"]}
    second = {"text": source["text"] + "\n# second browser\n", "version": source["version"]}
    responses = await asyncio.gather(
        client.post("/workflows/pipeline/example/save", json=first),
        client.post("/workflows/pipeline/example/save", json=second),
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    saved = (await client.get("/workflows/pipeline/example")).raise_for_status().json()
    assert saved["text"] in {first["text"], second["text"]}


@pytest.mark.asyncio
async def test_unrelated_recipe_edits_during_operation_and_active_recipe_is_pinned(
    client: httpx.AsyncClient,
    context: ApplicationContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    captured: list[bytes] = []

    async def workflow(
        key: str, values: Values, ctx: ApplicationContext, progress: Progress
    ) -> object:
        captured.append((ctx.paths.pipeline_config_dir / "example.toml").read_bytes())
        entered.set()
        await release.wait()
        return {"status": "valid"}

    monkeypatch.setattr(operations, "execute", workflow)
    original = (await client.get("/workflows/pipeline/example")).raise_for_status().json()
    token = await review(client, "run")
    started = (await client.post("/workflows/confirm", json=token)).raise_for_status().json()
    await asyncio.wait_for(entered.wait(), 3)

    unrelated = await client.post(
        "/workflows/acquisition/unrelated/save",
        json={"text": TEMPLATES["acquisition"], "version": ""},
    )
    assert unrelated.status_code == 200, unrelated.text

    blocked = await client.post(
        "/workflows/pipeline/example/save",
        json={
            "text": original["text"] + "\n# attempted while executing\n",
            "version": original["version"],
        },
    )
    assert blocked.status_code == 409 and "pipeline run operation" in blocked.text
    assert (await client.get("/workflows/pipeline/example")).raise_for_status().json()[
        "text"
    ] == original["text"]

    release.set()
    result = await settled(client, started["id"])
    assert result["state"] == "valid"
    assert captured == [original["text"].encode()]


@pytest.mark.asyncio
async def test_new_recipe_and_optimistic_edits(client: httpx.AsyncClient) -> None:
    inventory = (await client.get("/workflows")).raise_for_status().json()
    assert {family["family"] for family in inventory} == {
        "pipeline",
        "merge",
        "normalize",
        "convert",
        "import",
        "registration",
        "acquisition",
    }
    for workflow in inventory:
        if not (template := workflow["template"]):
            continue
        path = f"/workflows/{workflow['family']}/managed"
        initial = await client.post(path + "/save", json={"version": "", "text": template})
        assert initial.status_code == 200, initial.text
        version = initial.json()["version"]
        modified = {"text": template + "\n# Preserve this comment\n", "version": version}
        saved = (await client.post(path + "/save", json=modified)).raise_for_status().json()
        assert (await client.get(path)).json() == {
            "version": saved["version"],
            "text": modified["text"],
        }
        assert (await client.post(path + "/save", json=modified)).status_code == 409


@pytest.mark.asyncio
async def test_form_comments_and_exact_values(client: httpx.AsyncClient) -> None:
    text = TEMPLATES["pipeline"].replace('exchange = "bybit"', 'exchange = "bybit" # Exchange')
    response = await client.post(
        "/workflows/form", json={"text": text, "changes": {"requests.1.exchange": "example"}}
    )
    assert response.raise_for_status().json()["text"] == text.replace(
        'exchange = "bybit"', 'exchange = "example"'
    )
    merge = await client.post(
        "/workflows/form",
        json={"text": TEMPLATES["merge"], "changes": {"start_ns": "1727683200000000001"}},
    )
    assert "start_ns = 1727683200000000001" in merge.raise_for_status().json()["text"]


@pytest.mark.asyncio
async def test_form_append_preserves_existing_requests(client: httpx.AsyncClient) -> None:
    append = {
        "exchange": "binance",
        "instrument_type": "perpetual",
        "market_category": "linear",
        "identifier": "ETHUSDT",
        "data_type": "trades",
    }
    response = await client.post(
        "/workflows/form", json={"text": TEMPLATES["acquisition"], "changes": {}, "append": append}
    )
    text = response.raise_for_status().json()["text"]
    assert text.count("\n[[requests]]") == 2
    assert 'exchange = "bybit"' in text  # original request preserved
    assert 'identifier = "ETHUSDT"' in text
    assert 'exchange = "binance"' in text
    # Duplicate identity + data type is rejected.
    duplicate = await client.post(
        "/workflows/form", json={"text": text, "changes": {}, "append": append}
    )
    assert duplicate.status_code == 409
    # Same instrument with a different data type is legitimate.
    depth = await client.post(
        "/workflows/form",
        json={"text": text, "changes": {}, "append": {**append, "data_type": "order_book_l2"}},
    )
    assert depth.raise_for_status().json()["text"].count("\n[[requests]]") == 3
    # The appended document still validates as an acquisition recipe.
    saved = await client.post(
        "/workflows/acquisition/multi/save",
        json={"text": depth.raise_for_status().json()["text"], "version": ""},
    )
    assert saved.status_code == 200, saved.text


@pytest.mark.asyncio
async def test_missing_merge_inputs_preserve_evidence(client: httpx.AsyncClient) -> None:
    created = (
        (
            await client.post(
                "/workflows/merge/example/save", json={"text": TEMPLATES["merge"], "version": ""}
            )
        )
        .raise_for_status()
        .json()
    )
    token = (
        (
            await client.post(
                "/workflows/review",
                json={
                    "family": "merge",
                    "reference": "example",
                    "version": created["version"],
                    "action": "prepare",
                },
            )
        )
        .raise_for_status()
        .json()
    )
    started = (
        (await client.post("/workflows/confirm", json={"review": token["review"]}))
        .raise_for_status()
        .json()
    )
    result = await settled(client, started["id"])
    assert result["state"] in {"blocked", "failed"}, result
    run = result["run_id"]
    assert run.startswith("merge-")
    detail = (await client.get("/runs/" + run)).raise_for_status().json()
    assert detail["run"]["action"] == "Prepare"
    assert detail["attempts"]["total"] == 1


@pytest.mark.asyncio
async def test_registration_review_pins_a_single_retained_intent(
    client: httpx.AsyncClient, context: ApplicationContext
) -> None:
    item = await begin(context.paths, RunOperation.MERGE, "run", recipe="example")
    identity = "merge-execute-123"
    await item.finish(
        {
            "status": "complete",
            "execution": "complete",
            "verification": "verified",
            "registration": "pending",
            "execution_id": identity,
        }
    )
    target = context.paths.runs_dir / identity / "execution-intent.json"
    target.parent.mkdir(parents=True)
    target.write_text("{}")
    token = (
        (
            await client.post(
                "/workflows/review",
                json={"family": "merge", "reference": item.id, "action": "register"},
            )
        )
        .raise_for_status()
        .json()
    )
    target.write_text('{"changed":true}')
    assert (
        await client.post("/workflows/confirm", json={"review": token["review"]})
    ).status_code == 409
    assert (await client.get("/operations")).json()["operations"] == []


@pytest.mark.asyncio
async def test_conversion_binds_managed_recipe_only(client: httpx.AsyncClient) -> None:
    created = (
        (
            await client.post(
                "/workflows/merge/example/save", json={"text": TEMPLATES["merge"], "version": ""}
            )
        )
        .raise_for_status()
        .json()
    )
    body = {
        "name": "usd",
        "kind": "merge",
        "reference": "example",
        "version": created["version"],
        "target": "USD",
    }
    endpoint = "/workflows/convert/create"
    assert (
        await client.post(endpoint, json={**body, "reference": "../example"})
    ).status_code == 422
    assert (await client.post(endpoint, json={**body, "version": "0" * 64})).status_code == 409
    assert (await client.post(endpoint, json=body)).raise_for_status().json() == {"name": "usd"}
    assert (await client.post(endpoint, json=body)).status_code == 409
    recipe = (await client.get("/workflows/convert/usd")).raise_for_status().json()
    assert created["version"] in recipe["text"]
    assert 'target_quote = "USD"' in recipe["text"]


@pytest.mark.asyncio
async def test_diagnostics_scan_respects_record_limit(
    client: httpx.AsyncClient, context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge.orchestration.run_diagnostics import DiagnosticPage, DiagnosticReader
    from forge.shared.presentation.run_diagnostics import Diagnostic, EvidenceSource

    item = await begin(context.paths, RunOperation.MERGE, "run", recipe="example")
    await item.finish({"status": "failed"})
    source = EvidenceSource(context.paths.runs_dir / "engine-stderr.log", item.id, "merge")
    calls = 0

    async def load(reader: DiagnosticReader) -> DiagnosticPage:
        nonlocal calls
        calls += 1
        return DiagnosticPage(
            (Diagnostic("info", f"part {calls} token=redact", source),), (), (), True
        )

    monkeypatch.setattr(DiagnosticReader, "load", load)
    result = (
        (await client.get(f"/runs/{item.id}?view=diagnostics&limit=2")).raise_for_status().json()
    )
    assert calls == 2 and len(result["entries"]) == 2 and result["more"]
    assert result["entries"][1]["message"] == "part 2 token=[redacted]"


@pytest.mark.asyncio
async def test_exact_timestamp_precision(client: httpx.AsyncClient) -> None:
    text = TEMPLATES["pipeline"]
    raw = "2026-09-01T00:00:00.123456789Z"
    result = await client.post(
        "/workflows/form", json={"text": text, "changes": {"interval.start": raw}}
    )
    assert result.status_code == 422 and "microsecond" in result.text
    for value in (raw, f'"{raw}"', raw.replace("789Z", "000Z")):
        edited = "\n".join(
            f"start = {value}" if line.startswith("start = ") else line
            for line in text.splitlines()
        )
        response = await client.post(
            "/workflows/pipeline/test/save", json={"text": edited, "version": ""}
        )
        if "789" in value:
            assert response.status_code == 422 and "microsecond" in response.text
        else:
            assert response.status_code == 200


@pytest.mark.asyncio
async def test_replay_validation(client: httpx.AsyncClient) -> None:
    for payload in [b'{"version":1,"value":1.0}', b'{"version":1,"version":1}', b"{}"]:
        result = await client.post(
            "/research/replay?target=paper",
            content=payload,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert result.status_code == 422
    assert (await client.get("/operations")).json()["operations"] == []


@pytest.mark.engine
@pytest.mark.asyncio
async def test_owned_replay(client: httpx.AsyncClient, context: ApplicationContext) -> None:
    from .test_replay import ROOT, install

    install(context.paths, "paper")
    workload = ROOT / "engine/src/research/execution/examples/paper.json"
    result = await client.post(
        "/research/replay?target=paper",
        content=workload.read_bytes(),
        headers={"Content-Type": "application/octet-stream"},
    )
    identifier = result.raise_for_status().json()["id"]
    outcome = await settled(client, identifier)
    assert outcome["result"]["report"]["spent"] == "997"
    assert (await client.post(f"/operations/{identifier}/emergency-stop")).status_code == 409


@pytest.mark.asyncio
async def test_template_import(context: ApplicationContext) -> None:
    from forge.lab import projects
    from forge.studio import research

    paths = context.paths
    source = projects.initialize(paths, "base")
    projects.notebook(paths, source.id, "example")
    app = FastAPI()
    app.include_router(research.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        url = f"/projects/{source.id}/templates"
        draft = dict(name="custom", scope="project", files=["notebooks/example.ipynb"])
        assert (await session.post(url, json=draft)).status_code == 200
        assert (await session.post(url, json=draft)).status_code == 409
        assert (
            await session.post(url, json={**draft, "files": ["../outside.ipynb"]})
        ).status_code == 422
        assert (
            await session.post(url, json={**draft, "scope": "bundle", "files": ["../README.md"]})
        ).status_code == 409
        assert (await session.post(url, json={**draft, "scope": "bundle"})).status_code == 200
        route = "/research/bundles"
        ref = (await session.get(route)).json()[0]["reference"]
        params = dict(name="fork", reference=ref)
        preview = (await session.post(route, json=params)).raise_for_status().json()
        assert preview["project_id"] is None
        assert (await session.post(route, json=dict(params, confirm="0" * 64))).status_code == 409
        made = (
            (await session.post(route, json=dict(params, confirm=preview["digest"])))
            .raise_for_status()
            .json()
        )
        assert projects.resolve(paths, made["project_id"]).name == "fork"


@pytest.mark.asyncio
async def test_monitor_requires_reviewed_execution(client: httpx.AsyncClient) -> None:
    token = await review(client, "plan")
    for invalid in ({"monitor": True}, {"terminal": "sh -c"}, {"monitor": "yes"}):
        assert (await client.post("/workflows/confirm", json=token | invalid)).status_code == 422
    assert (await client.get("/operations")).json()["operations"] == []
    result = (await client.post("/workflows/confirm", json=token)).raise_for_status().json()
    assert not result["monitored"]
    assert (await client.post(f"/operations/{result['id']}/monitor")).status_code == 409
    await settled(client, result["id"])


@pytest.mark.asyncio
async def test_monitor_reopens_only_owned_job(
    context: ApplicationContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from forge.historical.engine import monitor

    sessions: list[monitor.Session] = []
    calls: list[str] = []
    ready = asyncio.Event()
    release = asyncio.Event()

    def launch(view: monitor.Session) -> bool:
        sessions.append(view)
        return True

    async def workflow(
        key: str, values: Values, ctx: ApplicationContext, progress: Progress
    ) -> object:
        assert not {"terminal", "monitor", "hold"} & values.keys()
        calls.append(key)
        ready.set()
        await release.wait()
        return {"state": "complete", "registration": "failed"}

    monkeypatch.setattr(monitor.Session, "launch", launch)
    monkeypatch.setattr(operations, "execute", workflow)
    app = FastAPI()
    app.include_router(operations.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as session:
        try:
            token = await review(session, "run")
            body = {**token, "monitor": True, "terminal": "konsole", "hold": True}
            first = (await session.post("/workflows/confirm", json=body)).raise_for_status().json()
            assert first["monitored"]
            await asyncio.wait_for(ready.wait(), 3)
            assert len(sessions) == 1
            assert sessions[0].terminal == "konsole" and sessions[0].hold
            assert first["id"] == (await session.post("/workflows/confirm", json=body)).json()["id"]
            assert (await session.post("/operations/foreign/monitor")).status_code == 404
            assert (await session.post(f"/operations/{first['id']}/monitor")).json() == {
                "opened": True
            }
            assert sessions == [sessions[0], sessions[0]]
            release.set()
            await settled(session, first["id"])
            assert calls == ["pipeline run"]
            assert sessions[0].state == "failed" and sessions[0].message == "partial"
        finally:
            release.set()
            await operations.shutdown(context)


def test_registration_progress_and_receipt_projection(context: ApplicationContext) -> None:
    from forge.application.controller import Operation
    from forge.orchestration.registry import bounded_summary

    receipt = {
        "registration": "interrupted",
        "transaction": "uncertain",
        "registration_phase": "transaction_commit",
        "registration_timings_ms": {"sqlite_writer_wait": 4.125, "other": 1},
        "evidence": ["private inventory"],
    }
    result = {"stages": {"normalize": {"result": receipt}}}
    op = Operation("test", "pipeline", result=result)
    op.record("register.sqlite_writer_wait")
    detail = operations.details(op, context)
    assert detail["events"][-1][1] == "register.sqlite_writer_wait"
    projected = detail["registrations"]["normalize"]
    assert projected["registration_timings_ms"] == {"sqlite_writer_wait": "4.125"}
    assert projected["transaction"] == "uncertain" and "evidence" not in projected
    details: Any = bounded_summary(result)["registration_details"]
    stage = details["normalize"]
    assert stage["registration_timings_ms"] == {"sqlite_writer_wait": 4.125}
    assert stage["registration_phase"] == "transaction_commit"


@pytest.mark.asyncio
async def test_form_remove_deletes_only_the_target_request(client: httpx.AsyncClient) -> None:
    append = {
        "exchange": "binance",
        "instrument_type": "perpetual",
        "market_category": "linear",
        "identifier": "ETHUSDT",
        "data_type": "trades",
    }
    text = (
        await client.post(
            "/workflows/form",
            json={"text": TEMPLATES["acquisition"], "changes": {}, "append": append},
        )
    ).json()["text"]
    assert text.count("\n[[requests]]") == 2
    removed = (
        await client.post("/workflows/form", json={"text": text, "changes": {}, "remove": [2]})
    ).json()["text"]
    assert removed.count("\n[[requests]]") == 1
    assert 'identifier = "ETHUSDT"' not in removed
    assert 'exchange = "bybit"' in removed
    # Removing the last request leaves a valid (empty) draft document.
    emptied = (
        await client.post("/workflows/form", json={"text": removed, "changes": {}, "remove": [1]})
    ).json()["text"]
    assert "\n[[requests]]" not in emptied
    # Out-of-range removal is rejected.
    bad = await client.post("/workflows/form", json={"text": removed, "changes": {}, "remove": [9]})
    assert bad.status_code == 422


def test_acquisition_progress_reports_physical_files_not_requests(
    context: ApplicationContext,
) -> None:
    state = ProgressState(total_requests=2)
    state.apply(ProgressEvent("files_discovered", archives=40))
    for request in (1, 2):
        state.apply(ProgressEvent("request_finished", request, request_outcome="successful"))
    for file in range(40):
        state.apply(ProgressEvent("queued", file_id=file))
    for file in range(35):
        state.apply(ProgressEvent("file_finished", file_id=file, file_outcome="reused"))
    state.apply(ProgressEvent("file_active", file_id=35, identity="a.zip", activity="Downloading"))
    snapshot = state.apply(
        ProgressEvent("file_active", file_id=36, identity="b.zip", activity="Verifying")
    )

    view = cast(dict[str, Any], operations.progress_view(snapshot, context))["acquisition"]
    assert view["files"] == {
        "resolved": 35,
        "total": 40,
        "remaining": 5,
        "downloaded": 0,
        "reused": 35,
        "failed": 0,
        "cancelled": 0,
    }
    assert view["requests"]["finished"] == 2 and view["provisional"] is True
    assert [item["activity"] for item in view["active"]] == ["Downloading", "Verifying"]


def test_operation_details_keep_the_newest_events(context: ApplicationContext) -> None:
    operation = Operation("id", "acquisition download")
    for index in range(30):
        operation.record(f"event {index}")
    info = operations.details(operation, context)
    assert info["event_total"] == 30
    assert [event[1] for event in info["events"]][-1] == "event 29"
    assert len(info["events"]) == 20
