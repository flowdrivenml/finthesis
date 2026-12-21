"""Fresh, scoped Bybit Quick Start with real managed Engines, SQLite and fixture HTTP."""

import asyncio
import gzip
import hashlib
import io
import json
import os
import shutil
import tomllib
import zipfile
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from forge.cli.main import main
from forge.datasets.deduplication import normalize_evidence
from forge.historical.archives import operation
from forge.historical.engine.managed import resolve
from forge.historical.normalization import execution
from forge.shared import compatibility
from forge.shared.database import connection as registry_paths
from forge.shared.database.migrations import migrate_database
from forge.shared.paths import ProjectPaths
from forge.workflows import Result, WorkflowError, Workflows

from .test_acquisition_execution import install_http

pytestmark = [pytest.mark.integration, pytest.mark.database]


def setup(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if os.getenv("FINTHESIS_TEST_PIPELINE") != "1":
        pytest.skip("Set FINTHESIS_TEST_PIPELINE=1 for managed Engines.")
    root = ProjectPaths.resolve()

    def isolated_directory(root: Path | None) -> Path:
        return workspace / "data/database"

    monkeypatch.setattr(registry_paths, "registry_directory", isolated_directory)
    for testing in (True, False):
        migrate_database(project_root=workspace, testing=testing)
    config = workspace / "data/.config"
    library = Path("data/.config/workflows/data_engineering/pipeline/bybit_quickstart.toml")
    (workspace / library).parent.mkdir(parents=True)
    shutil.copyfile(root.root / library, workspace / library)
    engine = config / "engine"
    shutil.copytree(root.engine_config_dir / "normalize", engine / "normalize")
    for name in ("pipeline", "normalize", "merge"):
        source = ("publication" if name == "merge" else name) + ".toml"
        shutil.copyfile(root.root / "scripts/install/runtime" / source, engine / f"{name}.toml")
    binaries = workspace / ".bin"
    binaries.mkdir()
    for target in ("normalize", "merge"):
        shutil.copy2(resolve(root, target), binaries)
    shutil.copy2(root.bin_dir / "manifest.json", binaries)
    settings = config / "forge/finthesis.toml"
    settings.parent.mkdir()
    settings.write_text(f"[storage]\ndata_root={json.dumps(str(workspace / 'output'))}\n")


def archives() -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for day in range(27, 30):
        start = datetime(2026, 10, day, 12, tzinfo=UTC)
        stamp = int(start.timestamp())
        date = start.date().isoformat()
        result[f"BTCUSDT{date}.csv.gz"] = gzip.compress(
            (
                "timestamp,symbol,side,size,price,tickDirection,trdMatchID,grossValue,homeNotional,foreignNotional,RPI\n"
                f"{stamp}.002,BTCUSDT,Buy,1,100,PlusTick,{day},1,1,100,0\n"
            ).encode()
        )
        depth = io.BytesIO()
        with zipfile.ZipFile(depth, "w") as archive:
            snapshot = {
                "topic": "orderbook.200.BTCUSDT",
                "type": "snapshot",
                "ts": stamp * 1000 + 1,
                "cts": stamp * 1000,
                "data": {
                    "s": "BTCUSDT",
                    "b": [["99", "1"]],
                    "a": [["101", "1"]],
                    "u": day,
                    "seq": day,
                },
            }
            archive.writestr(f"{date}_BTCUSDT_ob200.data", json.dumps(snapshot) + "\n")
        result[f"{date}_BTCUSDT_ob200.data.zip"] = depth.getvalue()
    return result


@pytest.mark.parametrize(
    "mode",
    [
        "fresh",
        "production",
        "resume",
        "standalone",
        "cli-normalize",
        "studio",
        pytest.param(
            "legacy",
            marks=pytest.mark.skipif(
                not os.getenv("FINTHESIS_TEST_LEGACY_NORMALIZER"),
                reason="Set FINTHESIS_TEST_LEGACY_NORMALIZER to a trusted pre-registration-protocol Engine.",
            ),
        ),
    ],
)
def test_quickstart_prerequisites(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
) -> None:
    monkeypatch.delenv("FINTHESIS_OFFLINE", raising=False)
    setup(workspace, monkeypatch)
    files = archives()
    market_requests: list[str] = []
    downloads: list[str] = []
    testing = mode != "production"
    recover = mode == "resume"
    missing = recover

    def http(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.bybit.com":
            market_requests.append(request.url.params["category"])
            assert request.url.path == "/v5/market/instruments-info"
            return httpx.Response(
                200,
                json={
                    "retCode": 1 if missing else 0,
                    "result": {
                        "category": "linear",
                        "list": [
                            {
                                "symbol": "BTCUSDT",
                                "baseCoin": "BTC",
                                "quoteCoin": "USDT",
                                "settleCoin": "USDT",
                                "status": "Trading",
                                "contractType": "LinearPerpetual",
                                "priceFilter": {"tickSize": "0.1"},
                                "lotSizeFilter": {"qtyStep": "0.001"},
                            }
                        ],
                    },
                },
            )
        assert request.url.host in {"public.bybit.com", "quote-saver.bycsi.com"}
        downloads.append(request.url.path)
        if request.url.path.endswith("/"):
            extension = ".zip" if "orderbook" in request.url.path else ".gz"
            links = "".join(
                f'<a href="{name}">archive</a>' for name in files if name.endswith(extension)
            )
            return httpx.Response(200, text=f"<pre><a href=../>../</a>{links}</pre>")
        return httpx.Response(
            200, stream=httpx.ByteStream(files[request.url.path.rsplit("/", 1)[-1]])
        )

    install_http(monkeypatch, http)
    monkeypatch.setattr(
        "forge.markets.service.open_configured_http_client", operation.open_configured_http_client
    )

    def invoke(action: str, name: str = "bybit_quickstart") -> tuple[int, dict[str, Any]]:
        code = main(
            [
                "--project-root",
                str(workspace),
                "--json",
                "pipeline",
                action,
                name,
                "--testing" if testing else "--production",
            ]
        )
        output = capsys.readouterr()
        assert not output.err, output.err
        return code, json.loads(output.out)

    assert invoke("plan")[0] == 0
    assert not market_requests and not downloads and not (workspace / "output").exists()
    ft = Workflows.open(project_root=workspace, testing=testing)
    if mode == "legacy":
        check_legacy_normalizer(ft, monkeypatch)
        assert market_requests == ["linear"] and len(downloads) == 8
        return
    if mode in {"standalone", "cli-normalize", "studio"}:
        raw = asyncio.run(
            ft.download(
                exchange="bybit",
                market="linear",
                instruments=["BTCUSDT"],
                streams=["trades", "order_book_l2"],
                start="2026-10-27",
                end="2026-10-30",
            )
        ).require_success()
        assert len(raw.archive_ids) == 6 and not market_requests
        with pytest.raises(WorkflowError):
            asyncio.run(ft.normalization(raw))
        assert not market_requests
        if mode == "studio":
            pytest.importorskip("fastapi")
            pins = asyncio.run(studio_bind(workspace))
            assert set(pins) == set(raw.archive_ids)
        elif mode == "standalone":
            asyncio.run(check_normalization_registration(ft, raw, monkeypatch))
        else:
            library = workspace / "data/.config/workflows/data_engineering"
            named = library / "normalization/selection.toml"
            named.parent.mkdir(exist_ok=True)
            named.write_text(
                (library / "pipeline/bybit_quickstart.toml")
                .read_text()
                .replace("version = 2", "version = 1")
            )
            args = [
                "--project-root",
                str(workspace),
                "--json",
                "normalize",
                "prepare",
                "selection",
                "--testing",
            ]
            main([*args, "--dry-run"])
            planned = json.loads(capsys.readouterr().out)
            assert planned["dry_run"] and planned["status"] != "prepared"
            assert not market_requests
            assert main(args) == 0
            prepared = json.loads(capsys.readouterr().out)
            assert prepared["engine_ready"]
        assert market_requests == ["linear"]
        assert len(downloads) == 8
        return
    code, report = invoke("run")
    assert market_requests == ["linear"], report.get("error")
    assert len(downloads) == 8, report.get("error")
    if recover:
        assert code == 2 and report["state"] == "blocked", report.get("error")
        assert report["stages"]["normalize"]["prerequisites"]["catalogue"]["counts"]["failed"] == 1
        monkeypatch.setenv("FINTHESIS_OFFLINE", "1")
        code, blocked = invoke("resume", report["run_id"])
        assert code == 2 and blocked["state"] == "blocked"
        assert (
            blocked["stages"]["normalize"]["prerequisites"]["catalogue"]["counts"]["unresolved"]
            == 1
        )
        assert market_requests == ["linear"] and len(downloads) == 8
        monkeypatch.delenv("FINTHESIS_OFFLINE")
        missing = False
        code, report = invoke("resume", report["run_id"])
        assert market_requests == ["linear", "linear"]
        assert len(downloads) == 8
    assert code == 0 and report["state"] == "complete", report.get("error")
    assert report["environment"] == ("testing" if testing else "production")
    assert report["registry_id"] == asyncio.run(ft.registry_id())
    normalize = report["stages"]["normalize"]
    assert normalize["specifications"][0]["namespace"] == compatibility.INSTRUMENT_NAMESPACE
    assert (
        normalize["prerequisites"]["historical_metadata"]["normalization_readiness"][
            "eligible_archives"
        ]
        == 6
    )
    assert normalize["result"]["registration"] == "registered"
    assert normalize["phases"]["historical_specifications"]["state"] == "complete"
    if recover:
        assert len(normalize["blocked_preparations"]) == 2
        assert "child_report" not in normalize and "child_report_sha256" not in normalize
        for failure in normalize["blocked_preparations"]:
            digest = hashlib.sha256(Path(failure["report"]).read_bytes()).hexdigest()
            assert digest == failure["report_sha256"]
    assert normalize["specifications"][0]["kind"] == "catalogue_inferred"
    assert (
        normalize["specifications"][0]["namespace"]
        == normalize["result"]["specifications"][0]["namespace"]
    )
    monkeypatch.setenv("FINTHESIS_OFFLINE", "1")
    result = asyncio.run(ft.load("pipeline", "bybit_quickstart").run())
    result.require_success()
    assert len(market_requests) == 1 + int(recover)
    assert len(downloads) == 8

    dataset = asyncio.run(ft.open_dataset(result))
    recorded = dataset.lineage()["registry_specifications"]
    assert len(recorded) == 2
    for action, identifier in (
        ("show", result.publication_ids[0]),
        ("lineage", result.file_ids[0]),
    ):
        flag = "--production" if not testing else "--testing"
        identity = ["--publication-id", str(identifier)] if action == "show" else [str(identifier)]
        assert main(["--project-root", str(workspace), "datasets", action, *identity, flag]) == 0
        assert "catalogue inferred" in capsys.readouterr().out
    inspection = asyncio.run(ft.datasets.inspect("lineage", file_id=result.file_ids[0]))
    assert list(inspection["registry_specifications"]) == recorded
    assert {s["kind"] for s in recorded} == {"catalogue_inferred"}
    assert {s["fingerprint"] for s in recorded} == {normalize["specifications"][0]["fingerprint"]}
    assert {s["stream_ids"][0] for s in recorded} == {
        "bybit.linear.perpetual.BTCUSDT.trades",
        "bybit.linear.perpetual.BTCUSDT.depth",
    }
    assert not asyncio.run(
        Workflows.open(project_root=workspace, testing=not testing).instruments(
            exchange="bybit", market="linear"
        )
    )
    if mode == "fresh" and find_spec("fastapi"):
        asyncio.run(studio_evidence(workspace, report["run_id"]))


async def studio_evidence(workspace: Path, run_id: str) -> None:
    from fastapi import FastAPI

    from forge.startup.context import build_context
    from forge.studio import datasets, operation_runs

    app = FastAPI()
    context = build_context(project_root=workspace, testing=True)
    app.include_router(datasets.router(context))
    app.include_router(operation_runs.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/"
    ) as client:
        records = (await client.get("/datasets?stage=Merged")).raise_for_status().json()
        key = records["rows"][0]["key"]
        detail = (await client.get(f"/datasets/{key}")).raise_for_status().json()
        assert any(
            item["label"] == "Specification · catalogue inferred" for item in detail["lineage"]
        ), detail.get("reason")
        report = (await client.get(f"/runs/{run_id}?view=report")).raise_for_status().json()
        assert any(t["title"] == "Historical specifications" for t in report["tables"])


async def studio_bind(workspace: Path) -> list[int]:
    from fastapi import FastAPI

    from forge.shared.errors import FinThesisError
    from forge.startup.context import build_context
    from forge.studio import datasets, workflow_composer
    from forge.studio.operation_recipes import TEMPLATES

    context = build_context(project_root=workspace, testing=True)
    app = FastAPI()
    app.include_router(datasets.router(context))
    app.include_router(workflow_composer.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/"
    ) as client:
        records = (await client.get("/datasets?stage=Raw")).raise_for_status().json()
        body = {
            "family": "normalize",
            "text": TEMPLATES["normalize"],
            "keys": [row["key"] for row in records["rows"]],
        }
        with pytest.raises(FinThesisError, match="catalogue"):
            await client.post("/composer/inputs", json=body)
        result = (
            (await client.post("/composer/inputs", json={**body, "resolve_specifications": True}))
            .raise_for_status()
            .json()
        )
        return [entry["archive_id"] for entry in tomllib.loads(result["text"])["archive_pins"]]


@pytest.mark.asyncio
async def test_offline_prevents_provider_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from forge.shared.config.models import HttpSettings
    from forge.shared.http.configured import OfflineError, open_configured_http_client

    monkeypatch.setenv("FINTHESIS_OFFLINE", "1")
    async with open_configured_http_client(HttpSettings()) as client:
        with pytest.raises(OfflineError, match="FINTHESIS_OFFLINE"):
            await client.get("https://invalid.invalid/")


async def check_normalization_registration(
    ft: Workflows, raw: Result, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise fresh, reused and retained jobs on the same disposable six archives."""
    original: Any = Path.open
    paths = ProjectPaths(ft.project_root, raw.data_root)

    def metadata_only(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path.is_relative_to(raw.data_root):
            assert not path.is_relative_to(paths.raw_dir), path
            assert path.suffix not in {".parquet", ".sha256"}, path
            assert path.name not in {
                "publication-checksums.json",
                "manifest.json",
                "processing-job.json",
                "processing-runtime.json",
            }, path
        return original(path, *args, **kwargs)

    events: list[str | None] = []
    with monkeypatch.context() as guarded:
        guarded.setattr(Path, "open", metadata_only)
        with guarded.context() as fresh:
            fresh.setattr(
                execution, "verify", Mock(side_effect=AssertionError("Redundant verification"))
            )
            done = (
                await ft.normalize(raw, progress=lambda event: events.append(event.stage))
            ).require_success()
        assert len(done.publication_ids) == 2
        report = done.report
        assert report["specifications"][0]["kind"] == "catalogue_inferred"
        assert set(report["source_archive_ids"].values()) == set(raw.archive_ids)
        assert report["registration"] == "registered"
        assert report["transaction"] == "committed" and report["receipt_persisted"]
        assert report["registration_phase"] == "complete"
        assert "register.sqlite_writer_wait" in events
        assert "receipt_persistence" in report["registration_timings_ms"]
        assert report["engine_finished_at"] <= report["evidence_received_at"]
        intent = Path(report["execution_receipt"])
        reused = (await ft.normalize(raw)).require_success()
        assert reused.report["engine_execution_skipped"]
        assert set(reused.publication_ids) == set(done.publication_ids)
        recovered = (await ft.register("normalize", intent)).require_success()
        assert recovered.report["catalogue_dataset_ids"] == report["catalogue_dataset_ids"]
        assert recovered.report["counts"]["new"] == 0
        # The maintenance review must use the currently managed verifier too.
        receipt = json.loads(
            await asyncio.to_thread(Path(report["registration_receipt"]).read_bytes)
        )
        item = receipt["evidence"][0]
        candidate = {
            "execution": receipt["execution"],
            "path": item["path"],
            "engine_publication_id": item["engine_dataset_id"],
            "namespace": item["instrument_namespace"],
            "inventory_sha256": item["inventory_sha256"],
            "registered_raw_sha256": item["raw_sha256"],
            "publication_id": report["publications"][item["path"]]["publication_id"],
            "files": [
                {
                    "id": ident,
                    "path": name,
                    "primary": str(Path(name).relative_to(item["path"])),
                    "sha256": item["inventory_sha256"][str(Path(name).relative_to(item["path"]))],
                }
                for name, ident in report["publications"][item["path"]]["files"].items()
            ],
        }
        with registry_paths.database_environment(testing=True):
            inspected = await asyncio.to_thread(
                normalize_evidence, paths, raw.registry_id, candidate
            )
        assert inspected["checksum_index_sha256"] == item["publication_checksums_sha256"]
        assert inspected["work_key"] == report["work_keys"][str(item["job_id"])]

    # Legacy recovery has an execution intent but no retained Engine registration result.
    # Neither a changed primary file nor a changed managed input can satisfy that intent.
    await asyncio.to_thread(Path(report["engine_result_path"]).unlink)
    publication = Path(next(iter(report["publications"])))
    sidecar = publication / "publication-checksums.json"
    backup = sidecar.rename(sidecar.with_suffix(".missing"))
    with pytest.raises(WorkflowError, match="validation failed"):
        await ft.register("normalize", intent)
    backup.rename(sidecar)
    primary = Path(next(iter(report["catalogue_dataset_ids"])))
    archive = Path(next(iter(next(iter(report["source_sha256_by_job"].values())))))
    for path in (primary, archive):
        original_bytes = path.read_bytes()
        path.write_bytes(bytes([original_bytes[0] ^ 1]) + original_bytes[1:])
        with pytest.raises(WorkflowError, match="validation failed|Raw archives changed"):
            await ft.register("normalize", intent)
        path.write_bytes(original_bytes)
    retry = (await ft.register("normalize", intent)).require_success()
    assert retry.report["catalogue_dataset_ids"] == report["catalogue_dataset_ids"]


def check_legacy_normalizer(ft: Workflows, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin an old executable, upgrade the isolated installation, interrupt and recover."""
    directory = ft.project_root / ".bin"
    executable = directory / "finthesis-normalize"
    manifest = directory / "manifest.json"
    original = manifest.read_bytes()
    current = executable.rename(directory / "current-normalizer")
    shutil.copy2(os.environ["FINTHESIS_TEST_LEGACY_NORMALIZER"], executable)
    managed = json.loads(original)
    with executable.open("rb") as source:
        managed["targets"]["normalize"]["sha256"] = hashlib.file_digest(
            source, "sha256"
        ).hexdigest()
    manifest.write_text(json.dumps(managed))
    pipeline = ft.load("pipeline", "bybit_quickstart")
    stopped = asyncio.run(pipeline.run(stop_after="normalize.prepare"))
    assert stopped.report["state"] == "stopped" and stopped.run_id
    current.replace(executable)
    manifest.write_bytes(original)

    with monkeypatch.context() as outage:
        outage.setattr(
            execution,
            "register_verified",
            AsyncMock(
                return_value={
                    "registration": "pending",
                    "registration_receipt": "injected",
                    "error": "Simulated registration outage",
                }
            ),
        )
        interrupted = asyncio.run(ft.resume(stopped.run_id))
        stage = interrupted.report["stages"]["normalize"]
        result = stage["result"]
        assert result["normalization"] == "complete" and result["verification"] == "verified"
        assert result["registration"] == "pending" and result["registration_version"] is None
        assert len(result["jobs"]) == 2 and len(result["source_archive_ids"]) == 6
        Path(result["engine_result_path"]).unlink()
    with monkeypatch.context() as resumed:
        resumed.setattr(
            execution,
            "execute_async",
            Mock(side_effect=AssertionError("Committed jobs must not run again")),
        )
        done = asyncio.run(ft.resume(stopped.run_id)).require_success()
        assert done.report["state"] == "complete"
        recovered = done.report["stages"]["normalize"]
        assert recovered["execution_intent"] == stage["execution_intent"]
        assert recovered["result"]["registration"] == "registered"
        assert recovered["result"]["transaction"] == "committed"
        assert recovered["result"]["counts"]["publications"] == 2
        assert done.report["stages"]["merge"]["result"]["registration"] == "registered"
