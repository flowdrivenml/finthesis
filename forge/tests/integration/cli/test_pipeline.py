"""Bounded end-to-end Forge pipeline using real Rust and SQLite."""

import asyncio
import gzip
import io
import json
import os
import shutil
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest

from forge.catalog.models import Instrument, Specification
from forge.catalog.service import add
from forge.cli.main import main
from forge.historical.archives.models import DiscoveredArchive
from forge.historical.archives.registry import CachedRemoteArchive, register_remote_archive
from forge.historical.archives.storage.acquire import acquire
from forge.historical.engine.managed import checksum, resolve
from forge.historical.merge import service as merge
from forge.historical.normalization import execution as normalize
from forge.historical.pipelines.config import load_recipe
from forge.shared.database.connection import database_environment
from forge.shared.database.testing import testing_connection as registry_connection
from forge.shared.database.testing import testing_dsn as registry_dsn
from forge.shared.http.client import open_http_client
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context
from forge.workflows import Progress, WorkflowError, Workflows

from .test_acquisition_execution import ImmediateLimiter, install_http

pytestmark = [pytest.mark.integration, pytest.mark.database]


@pytest.mark.parametrize(
    "interface", ["cli", "cli-convert", "cli-auto", "python", "python-publications"]
)
def test_prepared_stop_resume_and_new_run(
    workspace: Path,
    interface: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if os.getenv("FINTHESIS_TEST_PIPELINE") != "1":
        pytest.skip("Set FINTHESIS_TEST_PIPELINE=1 for managed engines and the testing registry.")
    root = ProjectPaths.resolve()
    from forge.shared.database import connection as registry_paths
    from forge.shared.database.migrations import migrate_database

    def local_directory(root: Path | None) -> Path:
        return workspace / "data/database"

    monkeypatch.setattr(registry_paths, "registry_directory", local_directory)
    migrate_database(project_root=workspace, testing=True)
    migrate_database(project_root=workspace, testing=False)
    dsn = registry_dsn(workspace)
    library = workspace / "data/.config/workflows/data_engineering/pipeline"
    library.mkdir(parents=True)
    engine_config = workspace / "data/.config/engine"
    engine_config.mkdir()
    automatic = interface == "cli-auto"
    convert = automatic or interface == "cli-convert"
    runtime_files = ["normalize.toml", "merge.toml", "pipeline.toml"]
    targets = ["normalize", "merge"]
    if convert or interface == "python-publications":
        runtime_files.append("convert.toml")
        targets.append("convert")
    for name in runtime_files:
        shutil.copyfile(
            root.root
            / "scripts/install/runtime"
            / ("publication.toml" if name in {"merge.toml", "convert.toml"} else name),
            engine_config / name,
        )
    shutil.copytree(root.engine_config_dir / "normalize", engine_config / "normalize")
    bin_dir = workspace / ".bin"
    bin_dir.mkdir()
    for target in targets:
        engine = resolve(root, target)
        shutil.copy2(engine, bin_dir / engine.name)
    manifest = json.loads((root.bin_dir / "manifest.json").read_bytes())
    if merge_override := os.environ.get("FINTHESIS_TEST_MERGE_BINARY"):
        fixture_binary = bin_dir / "finthesis-merge"
        shutil.copy2(merge_override, fixture_binary)
        manifest["targets"]["merge"]["sha256"] = checksum(fixture_binary)
    if convert:
        for target in targets:
            manifest["targets"][target]["features"] = []
    (bin_dir / "manifest.json").write_text(json.dumps(manifest))
    storage = workspace / "output"
    settings = workspace / "data/.config/forge/finthesis.toml"
    settings.parent.mkdir()
    settings.write_text(f"[storage]\ndata_root={json.dumps(str(storage))}\n")
    exchange = "binance" if automatic else "bybit"
    symbol = "ETHUSDT" if automatic else f"MFP{uuid4().hex[:12].upper()}USDT"
    bridge = "ETHUSDC"
    start = datetime(2026, 11, 19, tzinfo=UTC) if automatic else datetime(2026, 7, 9, tzinfo=UTC)
    end = datetime(2026, 11, 22, tzinfo=UTC) if automatic else datetime(2026, 7, 10, tzinfo=UTC)
    date = start.date().isoformat()

    async def seed() -> None:
        async with registry_connection(dsn) as connection:
            pairs = [(symbol, "USDT")]
            if automatic:
                pairs.append((bridge, "USDC"))
            for native, quote in pairs:
                await add(
                    connection,
                    Instrument(
                        exchange=exchange,
                        instrument_type="spot",
                        market_category="spot",
                        symbol=native,
                        base_asset="ETH" if automatic else "BTC",
                        quote_asset=quote,
                    ),
                )
                await add(
                    connection,
                    Specification(
                        instrument=f"{exchange}.spot.spot.{native}",
                        quantity_type="base",
                        tick_size=Decimal("0.01"),
                        valid_from=start,
                        valid_to=end,
                        provenance="Synthetic bounded pipeline integration fixture",
                    ),
                )

    asyncio.run(seed())
    recipe = library / "tiny.toml"
    request = f"""[[requests]]
exchange = "{exchange}"
instrument_type = "spot"
market_category = "spot"
data_type = "trades"
scope = {{ kind = "instrument", identifier = "{symbol}" }}
"""
    recipe.write_text(
        f"""version = {2 if automatic else 1}
[interval]
start = {start.isoformat()}
end = {end.isoformat()}
"""
        + ('[merge]\ntimeline_ordering = "chronological"\n' if automatic else "")
        + request
        + (request.replace(symbol, bridge) if automatic else "")
    )
    if convert:
        with recipe.open("a") as stream:
            stream.write('\n[convert]\ntarget_quote = "USDT"\nmax_staleness_ns = 60000000000\n')
    stamp = int(start.replace(hour=12).timestamp()) * 1000
    listings: dict[str, str] = {}
    if automatic:

        def zipped(native: str, day: int, offset: int, price: int) -> tuple[str, bytes]:
            day_start = start + timedelta(days=day)
            stem = f"{native}-trades-{day_start.date().isoformat()}"
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                micros = (stamp + day * 86_400_000) * 1000 + offset
                sequence = day * 2 + 7
                archive.writestr(
                    zipfile.ZipInfo(
                        f"{stem}.csv", (day_start.year, day_start.month, day_start.day, 0, 0, 0)
                    ),
                    f"{sequence},{price},3,{price * 3},{micros},false,true\n"
                    f"{sequence + 1},{price + 1},1,{price + 1},{micros + 1},true,true\n",
                )
            return f"{stem}.zip", data.getvalue()

        archives: dict[str, bytes] = {}
        for native, offset, price in ((symbol, 0, 200), (bridge, 2, 202)):
            prefix = f"data/spot/daily/trades/{native}/"
            daily = dict(zipped(native, day, offset, price) for day in range((end - start).days))
            archives.update(daily)
            keys = "".join(
                f"<Contents><Key>{prefix}{filename}</Key></Contents>" for filename in daily
            )
            listings[prefix] = (
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<IsTruncated>false</IsTruncated>{keys}</ListBucketResult>"
            )
        name = next(iter(archives))
        body = archives[name]
    else:
        name = f"{symbol}-{date}.csv.gz"
        body = gzip.compress(
            f"id,timestamp,price,volume,side,rpi\n7,{stamp},200,3,buy,0\n8,{stamp + 1},201,1,sell,0\n".encode()
        )
        archives = {name: body}
    calls: list[str] = []

    def http(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if prefix := request.url.params.get("prefix"):
            return httpx.Response(200, text=listings[prefix])
        if request.url.path.endswith("/"):
            return httpx.Response(
                200, text=f'<pre><a href=../>../</a><a href="{name}">archive</a></pre>'
            )
        filename = request.url.path.rsplit("/", 1)[-1]
        assert filename in archives
        return httpx.Response(200, stream=httpx.ByteStream(archives[filename]))

    install_http(monkeypatch, http)
    args = ["--project-root", str(workspace), "--json", "pipeline"]

    def invoke(*command: str) -> tuple[int, dict[str, Any]]:
        exit_code = main([*args, *command])
        output = capsys.readouterr()
        assert not output.err, output.err
        return exit_code, json.loads(output.out)

    code, plan = invoke("plan", "tiny", "--testing")
    assert code == 0 and plan["state"] == "planned", json.dumps(plan)
    if automatic:
        assert plan["conversion_reference_selection"]["mode"] == "automatic"
        assert "reference_stream_ids" not in plan["recipe"]["convert"]
        assert "deferred until merge registration" in plan["stages"]["convert"]
    assert not calls and not storage.exists()

    async def register_unrelated(
        instrument: str = symbol,
        content: bytes = body,
        *,
        exchange_quote: bool = False,
        depth: bool = False,
    ) -> int:
        config = load_recipe(recipe.read_bytes())
        registered_name = name.replace(symbol, instrument)
        if depth:
            registered_name = registered_name.replace(".csv.gz", ".zip")
        scoped = config.requests[0].model_copy(
            update={
                "scope": config.requests[0].scope.model_copy(update={"identifier": instrument}),
                "data_type": "order_book_l2" if depth else "trades",
            }
        )
        archive = DiscoveredArchive(
            request=scoped,
            interval=config.interval,
            filename=registered_name,
            source_object_key=f"unrelated/{registered_name}",
            download_url=f"https://fixture.test/{registered_name}",
        )
        async with registry_connection(dsn) as connection:
            if exchange_quote:
                await add(
                    connection,
                    Instrument(
                        exchange="bybit",
                        instrument_type="spot",
                        market_category="spot",
                        symbol=instrument,
                        base_asset="USDT",
                        quote_asset="USDC",
                    ),
                )
                await add(
                    connection,
                    Specification(
                        instrument=f"bybit.spot.spot.{instrument}",
                        quantity_type="base",
                        tick_size=Decimal("0.01"),
                        valid_from=start,
                        valid_to=end,
                        provenance="Synthetic bounded external reference fixture",
                    ),
                )
            async with connection.transaction():
                remote = await register_remote_archive(connection, archive)
            async with open_http_client(
                limiter=ImmediateLimiter(1),
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(200, stream=httpx.ByteStream(content))
                ),
            ) as client:
                result = await acquire(
                    connection,
                    client,
                    CachedRemoteArchive(
                        remote.id,
                        archive.source_object_key,
                        registered_name,
                        start,
                        end,
                        archive.download_url,
                        None,
                        None,
                        None,
                    ),
                    storage / "raw",
                )
        return result.local_archive_id

    unrelated = asyncio.run(register_unrelated())
    if interface == "python-publications":
        reference_symbol = f"MFR{uuid4().hex[:12].upper()}USDC"
        body_reference = gzip.compress(
            f"id,timestamp,price,volume,side,rpi\n21,{stamp - 100},1.01,3,buy,0\n".encode()
        )
        reference_archive = asyncio.run(
            register_unrelated(
                reference_symbol,
                body_reference,
                exchange_quote=True,
            )
        )
        depth_data = io.BytesIO()
        with zipfile.ZipFile(depth_data, "w") as archive:
            archive.writestr(
                "depth.data",
                json.dumps(
                    {
                        "topic": f"orderbook.50.{symbol}",
                        "ts": stamp,
                        "cts": stamp,
                        "type": "snapshot",
                        "data": {
                            "s": symbol,
                            "a": [["202", "1"]],
                            "b": [["198", "1"]],
                            "u": 1,
                            "seq": 1,
                        },
                    }
                )
                + "\n",
            )
        depth_archive = asyncio.run(register_unrelated(content=depth_data.getvalue(), depth=True))
        asyncio.run(
            interact_publications(
                workspace, (unrelated, depth_archive), reference_archive, reference_symbol, symbol
            )
        )
        return
    ft = Workflows.open(project_root=workspace, testing=True)

    async def execute(stop: bool) -> dict[str, Any]:
        from forge.historical.pipelines.progress import PipelineSnapshot

        events: list[Progress] = []
        request = ft.load("pipeline", "tiny")
        assert (await request.validate()).status == "valid"
        preview = await request.plan()
        assert preview.status == "planned"
        assert json.loads(json.dumps(preview.report["recipe"], default=str)) == plan["recipe"]
        operation = await request.run(
            progress=events.append, stop_after="normalize.prepare" if stop else None
        )
        assert any(isinstance(event.snapshot, PipelineSnapshot) for event in events)
        assert events[-1].run_id == operation.run_id
        if not stop:
            operation.require_success()
            assert operation.publication_ids and operation.file_ids
            assert (await ft.open_dataset(operation)).select(symbol=symbol).exact_rows == 2
        return operation.report

    if interface == "python":
        stopped, code = asyncio.run(execute(True)), 0
    else:
        code, stopped = invoke("run", "tiny", "--testing", "--stop-after", "normalize.prepare")
    assert code == 0, stopped.get("error")
    assert stopped["state"] == "stopped"
    run_id = str(stopped["run_id"])
    prepared = stopped["stages"]["normalize"]["prepared"]
    selected = json.loads(Path(prepared["report"]).read_text())["requests"][0]
    assert selected["request_index"] == 1
    assert len(selected["selected_archives"]) == (3 if automatic else 1)
    assert selected["selected_archives"][0]["local_id"] != unrelated
    acquire_stage = stopped["stages"]["acquire"]
    child = json.loads(Path(acquire_stage["child_report"]).read_text())
    assert child["requests"][0]["index"] == 0
    selected_id = selected["selected_archives"][0]["local_id"]
    pin = next(
        archive
        for archive in child["selection"]["archives"]
        if archive["local_archive_id"] == selected_id
    )
    assert stopped["stages"]["merge"]["state"] == "pending"

    original_recipe = recipe.read_bytes()
    recipe.write_text("version = 999")
    from forge.historical.recipe_dependencies import inspect_references
    from forge.shared.config.deletion import delete_recipe

    paths = ProjectPaths(workspace, storage)
    archived = delete_recipe(
        paths,
        "pipeline",
        "tiny",
        apply=True,
        dependencies=lambda target: inspect_references(paths, "pipeline", target),
    )
    assert archived.status == "deleted"
    assert not recipe.exists()
    snapshot = Path(stopped["submitted_config"])
    assert snapshot.read_bytes() == original_recipe
    (engine_config / "normalize.toml").write_text("deliberately invalid")

    pinned_input = storage / "raw" / pin["relative_path"]
    isolated = pinned_input.with_suffix(".held")
    pinned_input.rename(isolated)
    try:
        code, missing = invoke("resume", run_id, "--testing")
        assert code != 0
        assert "unavailable" in missing["error"]
        assert missing["stages"]["merge"]["state"] == "pending"
    finally:
        isolated.rename(pinned_input)

    async def unavailable(*_: object, **__: object) -> dict[str, str]:
        return {
            "registration": "pending",
            "registration_receipt": "injected",
            "error": "Simulated registration outage",
        }

    with monkeypatch.context() as fixture:
        fixture.setattr(normalize, "register_verified", unavailable)
        code, registration_pending = invoke("resume", run_id, "--testing")
    assert code == 2, registration_pending.get("error")
    assert registration_pending["stages"]["normalize"]["result"]["verification"] == "verified"
    assert registration_pending["stages"]["merge"]["state"] == "pending"
    normalization_intent = registration_pending["stages"]["normalize"]["execution_intent"]

    with monkeypatch.context() as fixture:
        fixture.setattr(merge, "register_verified", unavailable)
        code, merge_pending = invoke("resume", run_id, "--testing")
    assert code == 2, merge_pending.get("error")
    assert merge_pending["stages"]["normalize"]["execution_intent"] == normalization_intent
    assert merge_pending["stages"]["merge"]["result"]["verification"] == "verified"
    merge_intent = merge_pending["stages"]["merge"]["execution_intent"]
    if interface == "python":
        retained = asyncio.run(ft.resume(run_id))
        assert retained.run_id == run_id
        finished, code = retained.require_success().report, 0
        assert asyncio.run(ft.runs.list(operation="pipeline"))[0].status == "completed"
        assert asyncio.run(ft.runs.report(run_id))
    else:
        code, finished = invoke("resume", run_id, "--testing")
    assert code == 0, finished.get("error")
    assert finished["state"] == "complete"
    assert snapshot.read_bytes() == original_recipe and not recipe.exists()
    assert finished.get("execution_registry_status") == "finalized"
    stages = cast(dict[str, dict[str, Any]], finished["stages"])
    assert stages["merge"]["execution_intent"] == merge_intent
    assert stages["normalize"]["execution_intent"] == normalization_intent
    assert stages["normalize"]["primary_file_ids"] == stages["merge"]["upstream_file_ids"]
    assert len(stages["merge"]["primary_file_ids"]) == (3 if automatic else 1)
    merged_path = Path(json.loads(Path(merge_intent).read_text())["path"])
    assert json.loads((merged_path / "manifest.json").read_text())["events_written"] == (
        12 if automatic else 2
    )
    if convert:
        converted = stages["convert"]["result"]
        assert converted["status"] == "complete"
        assert len(converted["jobs"]) == 1
        job = converted["jobs"][0]
        assert len(job["work_key"]) == 64 and job["registration"] == "not_available"
        manifest = json.loads(Path(job["publication"]["manifest"]).read_text())
        assert manifest["statistics"]["identity"] >= 2
        if automatic:
            from forge.historical.conversion.contract import Job
            from forge.historical.engine.work import WorkIndex

            resolution = job["reference_resolution"]
            expected = [f"binance.spot.spot.{native}.trades" for native in (bridge, symbol)]
            assert resolution["mode"] == "automatic" and resolution["validation"] == "passed"
            assert resolution["ranking"]["status"] == "Ranking not required for route selection."
            assert [item["stream_id"] for item in resolution["selected"]] == expected
            assert resolution["routes"]["USDC"]["potential"] == [
                [["USDC", "ETH", "USDT"], expected]
            ]
            assert manifest["statistics"]["converted"] == 3
            assert manifest["statistics"]["identity"] == 6
            assert manifest["statistics"]["unavailable"] == 3
            pub_id = resolution["source_registry_publication_id"]
            assert (
                pub_id
                == next(iter(stages["merge"]["result"]["publications"].values()))["publication_id"]
            )
            pipeline_job = Job.model_validate_json(Path(job["submission"]["path"]).read_bytes())
            assert [identity.symbol for identity in pipeline_job.conversion.references] == [
                bridge,
                symbol,
            ]

            def standalone(*arguments: str) -> tuple[int, dict[str, Any]]:
                code = main(["--project-root", str(workspace), "--json", "convert", *arguments])
                output = capsys.readouterr()
                assert not output.err, output.err
                return code, json.loads(output.out)

            code, created = standalone(
                "new",
                "same-source",
                "--from-publication",
                str(pub_id),
                "--target-quote",
                "USDT",
                "--testing",
            )
            assert code == 0, created
            code, validation = standalone("validate", "same-source")
            assert code == 0, validation
            from forge.shared.config.toml import dumps

            acquisition_recipe = paths.acquisition_config_dir / "pipeline-acquisition.toml"
            acquisition_recipe.parent.mkdir(parents=True, exist_ok=True)
            acquisition_recipe.write_text(
                dumps(load_recipe(original_recipe).acquisition().model_dump(exclude_none=True))
            )
            code, created = standalone(
                "new",
                "same-lineage",
                "--from-acquisition",
                acquisition_recipe.stem,
                "--target-quote",
                "USDT",
            )
            assert code == 0, created

            with monkeypatch.context() as comparison:

                async def no_reuse(_index: WorkIndex, _keys: list[str]) -> dict[str, Any]:
                    return {}

                comparison.setattr(WorkIndex, "peek", no_reuse)
                for name in ("same-lineage", "same-source"):
                    code, standalone_report = standalone("prepare", name, "--testing")
                    assert code == 0, standalone_report
                    assert standalone_report["compatibility"] == "validated"
                    standalone_job = Job.model_validate_json(
                        Path(standalone_report["jobs"][0]["path"]).read_bytes()
                    )
                    assert standalone_job.source == pipeline_job.source
                    assert standalone_job.conversion == pipeline_job.conversion
            code, reused = standalone("run", standalone_report["job_path"], "--testing")
            assert code == 0 and reused["disposition"] == "reused", reused
        code, resumed = invoke("resume", run_id, "--testing")
        assert code == 0 and resumed["state"] == "complete"

        async def indexed_output() -> None:
            from forge.orchestration.registry import show_index

            with database_environment(testing=True):
                record = await show_index(ProjectPaths(workspace, storage), run_id)
            assert record is not None and record["status"] == "completed"
            assert len(record["attempts"]) == 5
            assert any(
                item["stage"] == "convert"
                and item["kind"] == "conversion_output_ref"
                and item["reference"] == job["work_key"]
                for item in record["resources"]
            )

        asyncio.run(indexed_output())

        async def parent_identity() -> str:
            async with registry_connection(dsn) as connection:
                cursor = await connection.execute(
                    "SELECT parent_run_id FROM historical_execution_runs WHERE run_id=?",
                    (acquire_stage["child_run_id"],),
                )
                record = await cursor.fetchone()
                assert record is not None
                return str(record[0])

        assert asyncio.run(parent_identity()) == run_id
    recipe.write_bytes(original_recipe)
    shutil.copyfile(
        root.root / "scripts/install/runtime/normalize.toml", engine_config / "normalize.toml"
    )
    with monkeypatch.context() as fixture:

        def unexpected_execution(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("Equivalent pipeline work launched a materializing engine.")

        fixture.setattr(normalize, "supervise", unexpected_execution)
        fixture.setattr(merge, "supervise", unexpected_execution)
        if interface == "python":
            second, code = asyncio.run(execute(False)), 0
        else:
            code, second = invoke("run", "tiny", "--testing")
    assert code == 0, second.get("error")
    assert second["run_id"] != run_id
    new_stages = cast(dict[str, dict[str, Any]], second["stages"])
    for stage in ("normalize", "merge"):
        assert stages[stage]["primary_file_ids"] == new_stages[stage]["primary_file_ids"]
        assert new_stages[stage]["result"]["disposition"] == "reused"
    if convert:
        second_conversion = new_stages["convert"]["result"]
        assert second_conversion["disposition"] == "reused"
        assert (
            second_conversion["jobs"][0]["work_key"]
            == stages["convert"]["result"]["jobs"][0]["work_key"]
        )
    assert sorted(Path(path).name for path in calls if Path(path).name in archives) == sorted(
        archives
    )

    if interface == "cli":
        original = Path(normalization_intent).with_name("submitted-batch.json")
        prepared = json.loads(original.read_bytes())
        first_job = prepared["jobs"][0]
        second_id = (uuid4().int & (2**62 - 1)) + 1
        new_output = storage / "datasets" / "normalized" / str(second_id)
        another_job = {
            **first_job,
            "job_id": second_id,
            "dataset_id": second_id,
            "tasks": [
                {**task, "stream_rank": task["stream_rank"] + 1} for task in first_job["tasks"]
            ],
            "output": {
                **first_job["output"],
                "dataset_path": str(new_output),
                "staging_path": str(new_output.with_suffix(".staging")),
            },
        }
        requested = workspace / "mixed-batch.json"
        prepared["jobs"].append(another_job)
        requested.write_text(json.dumps(prepared))
        supervisor = normalize.supervise
        submitted_counts: list[int] = []

        async def record(argv: list[str], root: Path, directory: Path) -> tuple[int, bool]:
            source = Path(argv[argv.index("--batch") + 1])
            submitted_counts.append(
                len(json.loads(await asyncio.to_thread(source.read_bytes))["jobs"])
            )
            return await supervisor(argv, root, directory)

        with monkeypatch.context() as fixture, database_environment(testing=True):
            fixture.setattr(normalize, "supervise", record)
            mixed = asyncio.run(
                normalize.execute_async(ProjectPaths(workspace, storage), requested)
            )
        assert mixed["status"] == "complete", mixed.get("error")
        assert mixed["disposition"] == "mixed" and submitted_counts == [1]
        assert mixed["counts"]["requested"] == 2
        assert mixed["counts"]["reused"] == 1
        assert mixed["counts"]["executed"] == 1
        assert set(stages["normalize"]["primary_file_ids"]) < set(
            mixed["catalogue_dataset_ids"].values()
        )
        assert new_output.is_dir()


async def interact_publications(
    workspace: Path,
    archive_ids: tuple[int, int],
    reference_archive: int,
    reference_symbol: str,
    market_symbol: str,
) -> None:
    """Run exact standalone operations and compare retained evidence with SQLite."""
    from forge.datasets import deduplication, explicit_delete
    from forge.historical.engine.pipeline_runtime import PipelineConfiguration

    paths = build_context(project_root=workspace, testing=True).paths
    config = PipelineConfiguration(paths)
    baseline = config.snapshot()
    setting = "normalize.resources.workers"
    config.apply(
        config.propose(baseline, config.patch(baseline.data, setting, "1")), acknowledge_risk=True
    )
    field = next(item for item in config.fields(config.snapshot()) if item["path"] == setting)
    assert field["configured"] == field["effective"] == 1

    ft = Workflows.open(project_root=workspace, testing=True)
    instruments = await ft.instruments(exchange="bybit", market="spot", search=market_symbol)
    assert instruments[0].symbol == market_symbol
    selected = ft.acquisition(
        exchange="bybit",
        market="spot",
        instruments=[market_symbol],
        streams=["trades"],
        start="2026-07-09",
        end="2026-07-10",
    )
    assert (await selected.validate()).status == "valid"
    assert (await selected.plan()).report

    exact = await ft.normalization(archive_ids)
    assert (await exact.validate()).status == "valid"
    prepared = await exact.prepare()
    assert prepared.report["engine_ready"]
    assert set(pin[0] for pin in prepared.report["exact_raw_inputs"].values()) == set(archive_ids)
    normalized = (await ft.execute("normalize", prepared)).require_success()
    assert all(job["registration"] == "registered" for job in normalized.report["registrations"])
    assert len(normalized.file_ids) == 2

    async def publication_for(file_id: int) -> int:
        async with registry_connection(registry_dsn(workspace)) as connection:
            row = await (
                await connection.execute(
                    "SELECT publication_id FROM historical_datasets WHERE id=?", (file_id,)
                )
            ).fetchone()
            assert row
            return int(row[0])

    assert set(normalized.publication_ids) == {
        await publication_for(identity) for identity in normalized.file_ids
    }
    reused = (await exact.prepare()).require_success()
    assert reused.prepared_path is None and reused.report["disposition"] == "reused"
    assert set(reused.publication_ids) == set(normalized.publication_ids)
    with pytest.raises(WorkflowError, match=r"recipe.run"):
        await ft.execute("normalize", reused)
    reviewed = await ft.merging(normalized)
    validated = (await reviewed.validate()).report
    assert set(validated["recipe"]["publication_ids"]) == set(normalized.publication_ids)
    assert set(validated["recipe"]["dataset_ids"]) == set(normalized.file_ids)
    merged = (await ft.execute("merge", await reviewed.prepare())).require_success()
    assert (
        merged.report["verification"] == "verified"
        and merged.report["registration"] == "registered"
    )
    assert merged.publication_ids == (await publication_for(merged.file_ids[0]),)
    assert await ft.datasets.inspect("partitions", publication_id=merged.publication_ids[0])
    assert (await ft.datasets.inspect("head", file_id=merged.file_ids[0]))["rows"]
    assert (await ft.datasets.inspect("lineage", file_id=merged.file_ids[0]))["parents"]

    async def convert_publication(
        target: str, external_id: int | None = None, picked: str | None = None
    ) -> dict[str, Any]:
        request = await ft.conversion(
            merged,
            target=target,
            max_staleness_ns=60000000000,
            reference_stream_ids=[picked] if picked else None,
            reference_publication_id=external_id,
        )
        assert (await request.validate()).status == "valid"
        prepared = await request.prepare()
        assert prepared.report["compatibility"] == "validated", prepared.report.get(
            "compatibility_blockers"
        )
        if external_id:
            reference = prepared.report["jobs"][0]["references"][0]
            assert reference["provider"] == "external" and reference["stream_id"] == picked
            assert reference["merge_registry_publication_id"] == external_id
        converted = (await ft.execute("convert", prepared)).require_success()
        job: dict[str, Any] = converted.report["jobs"][0]
        assert job["execution"] == "complete"
        assert job["verification"] == "verified" and job["indexing"] == "complete"
        assert job["registration"] == "not_available"
        assert converted.output_refs == (job["work_key"],)
        assert (await ft.open_dataset(converted)).streams_by_key
        reuse = (await request.prepare()).require_success()
        assert reuse.prepared_path is None and reuse.output_refs == converted.output_refs
        with pytest.raises(WorkflowError, match=r"recipe.run"):
            await ft.execute("convert", reuse)
        checked = (await request.run()).require_success()
        assert checked.output_refs == reuse.output_refs
        return job

    identity = await convert_publication("USDT")
    manifest = json.loads(
        await asyncio.to_thread(Path(identity["publication"]["manifest"]).read_bytes)
    )
    assert manifest["statistics"]["identity"] >= 2
    reference = await ft.merge(await ft.normalize([reference_archive]))
    stream = (await ft.open_dataset(reference)).select(symbol=reference_symbol)
    assert stream.identity
    external = await convert_publication(
        "USDC", reference.publication_ids[0], str(stream.identity["stream_id"])
    )
    source = Path(external["publication"]["manifest"])
    manifest = json.loads(await asyncio.to_thread(source.read_bytes))
    assert manifest["statistics"]["converted"] >= 2
    with database_environment(testing=True):
        preview = await explicit_delete.preview(
            paths, [], [external["work_key"]], [], cascade=False
        )
        await asyncio.to_thread(deduplication.save_preview, paths, preview)
        assert await asyncio.to_thread(source.is_file)
        plan = await asyncio.to_thread(
            deduplication.load_preview, paths, Path(str(preview["report_path"]))
        )
        deleted = await explicit_delete.apply(paths, plan)
        assert deleted["removed_conversion_refs"] == [external["work_key"]]
        assert not await asyncio.to_thread(source.exists)
