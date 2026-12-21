"""Measure real managed historical jobs with interchangeable monitor modes.

From a development checkout on Linux, build Studio and install Playwright Chromium.
Build cargo release binaries twice with --no-default-features --features historical
and --features historical,monitor-tui respectively. Copy the three binaries from
each build to separate directories. Run under an isolated graphical session with
a supported terminal for native trials, e.g.

forge/.venv/bin/python scripts/benchmark_monitors.py --headless DIR1 --monitor DIR2

Each JSON line describes one fresh testing registry, six in-memory ZIP archives
and all three Rust execution passes. GNU time measures the execution commands
and observer separately. It excludes Forge preparation, registration, preflight
and browser startup. Throughput counts input rows once across the three passes.
Native frame counts sample the display channel at 20 ms while jobs run, including
stage boundaries. Browser counts track Studio progress responses from confirmation
until final status. Neither counts individual worker events.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from forge.catalog.models import Instrument, Specification
from forge.catalog.service import add
from forge.historical.engine import monitor
from forge.historical.engine.managed import checksum
from forge.shared.database.connection import database_environment
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.testing import testing_connection, testing_dsn
from forge.startup.context import build_context
from forge.studio.server import serve
from forge.tests.integration.cli.test_acquisition_execution import install_http
from forge.workflows import Workflows

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 11, 19, tzinfo=UTC)
END = START + timedelta(days=3)
PAIRS = (("ETHUSDT", "USDT"), ("ETHUSDC", "USDC"))
STAGES = ("normalize", "merge", "convert")
MODES = ("headless", "disabled", "native", "browser", "both")


def install_archives(patch: pytest.MonkeyPatch, rows: int) -> None:
    """Scale the Binance pipeline integration fixture, with no external network."""
    archives: dict[str, bytes] = {}
    listings: dict[str, str] = {}
    for offset, (symbol, _) in enumerate(PAIRS):
        prefix = f"data/spot/daily/trades/{symbol}/"
        entries = []
        for day in range(3):
            date = START + timedelta(days=day)
            micros = int(date.timestamp()) * 1_000_000 + offset
            name = f"{symbol}-trades-{date.date()}"
            price = 200 + offset
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as archive:
                archive.writestr(
                    zipfile.ZipInfo(name + ".csv", (2026, 11, date.day, 0, 0, 0)),
                    "".join(
                        f"{day * rows + i + 1},{price},3,{price * 3},{micros + 2 * i},false,true\n"
                        for i in range(rows)
                    ),
                )
            archives[name + ".zip"] = buf.getvalue()
            entries.append(f"<Contents><Key>{prefix}{name}.zip</Key></Contents>")
        listings[prefix] = (
            '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f"<IsTruncated>false</IsTruncated>{''.join(entries)}</ListBucketResult>"
        )

    def reply(request: httpx.Request) -> httpx.Response:
        if prefix := request.url.params.get("prefix"):
            return httpx.Response(200, text=listings[prefix])
        payload = archives[request.url.path.rsplit("/", 1)[-1]]
        return httpx.Response(200, stream=httpx.ByteStream(payload))

    install_http(patch, reply)


async def prepare(root: Path, binaries: Path, headless: bool) -> None:
    (root / "forge").mkdir()
    (root / "forge/pyproject.toml").touch()
    (root / "engine").mkdir()
    folder = root / ".bin"
    folder.mkdir()
    config = root / "data/.config/engine"
    shutil.copytree(ROOT / "data/.config/engine/normalize", config / "normalize")
    targets = {}
    for stage in STAGES:
        target = folder / f"finthesis-{stage}"
        shutil.copy2(binaries / target.name, target)
        targets[stage] = {
            "sha256": checksum(target),
            "features": ["historical"] + ([] if headless else ["monitor-tui"]),
        }
    (folder / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "targets": targets})
    )
    for stage in (*STAGES, "pipeline"):
        source = "publication" if stage in ("merge", "convert") else stage
        shutil.copyfile(
            ROOT / f"scripts/install/runtime/{source}.toml", config / f"{stage}.toml"
        )
    library = root / "data/.config/workflows/data_engineering/pipeline"
    library.mkdir(parents=True)
    migrate_testing_database(project_root=root)
    recipe = f"""version = 2
[interval]
start = {START.isoformat()}
end = {END.isoformat()}
[merge]
timeline_ordering = "chronological"
[convert]
target_quote = "USDT"
max_staleness_ns = 60000000000
"""
    async with testing_connection(testing_dsn(root)) as connection:
        for symbol, quote in PAIRS:
            await add(
                connection,
                Instrument(
                    exchange="binance",
                    instrument_type="spot",
                    market_category="spot",
                    symbol=symbol,
                    base_asset="ETH",
                    quote_asset=quote,
                ),
            )
            await add(
                connection,
                Specification(
                    instrument=f"binance.spot.spot.{symbol}",
                    quantity_type="base",
                    tick_size=Decimal("0.01"),
                    valid_from=START,
                    valid_to=END,
                    provenance="Bounded monitor benchmark fixture",
                ),
            )
            recipe += f"""[[requests]]
exchange = "binance"
instrument_type = "spot"
market_category = "spot"
data_type = "trades"
scope = {{ kind = "instrument", identifier = "{symbol}" }}
"""
    (library / "benchmark.toml").write_text(recipe)


async def browser(root: Path, native: bool) -> tuple[int, float]:
    ready = asyncio.get_running_loop().create_future()
    context = build_context(project_root=root, testing=True)
    server = asyncio.create_task(serve(context, port=None, browser=False, ready=ready))
    try:
        await asyncio.wait((ready, server), return_when=asyncio.FIRST_COMPLETED)
        if server.done():
            await server
        node = await asyncio.create_subprocess_exec(
            "node",
            str(ROOT / "scripts/benchmark_monitors.mjs"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            output, _ = await node.communicate(
                json.dumps({"url": ready.result(), "native": native}).encode()
            )
        finally:
            if node.returncode is None:
                with suppress(ProcessLookupError):
                    node.terminate()
                await node.wait()
        if node.returncode:
            raise RuntimeError("Browser did not confirm pipeline completion.")
        result = json.loads(output)
        return int(result["snapshots"]), float(result["elapsed_s"])
    finally:
        server.cancel()
        with suppress(asyncio.CancelledError):
            await server


def timer(root: Path, label: str) -> list[str]:
    return ["/usr/bin/time", "-a", "-o", str(root / label), "-f", "%e %U %S %M"]


def measure(root: Path, label: str) -> dict[str, float]:
    elapsed, user, system, rss = (root / label).read_text().split()
    return {
        "wall_s": float(elapsed),
        "cpu_s": round(float(user) + float(system), 2),
        "rss_kib": int(rss),
    }


async def count_frames(directory: Path, child: asyncio.subprocess.Process) -> int:
    """Count sampled frame updates while a live observer has negotiated its size."""
    seen: set[int] = set()
    while True:
        if (directory / "size").is_file():
            with suppress(FileNotFoundError):
                seen.add((directory / "frame.json").stat().st_mtime_ns)
        if child.returncode is not None:
            return len(seen)
        await asyncio.sleep(0.02)


def verify_pipeline(root: Path, rows: int) -> int:
    """Check output accounting and retained progress independently of presentation."""
    (directory,) = (root / "data/runs").glob("pipeline-*")
    report = json.loads((directory / "report.json").read_bytes())
    (job,) = report["stages"]["convert"]["result"]["jobs"]
    manifest = json.loads(Path(job["publication"]["manifest"]).read_bytes())
    # The first non-target event of each day has no eligible prior reference.
    expected = {"identity": rows * 3, "converted": rows * 3 - 3, "unavailable": 3}
    if report["state"] != "complete" or any(
        manifest["statistics"][key] != count for key, count in expected.items()
    ):
        raise RuntimeError("Processing outcome differs from the reference pipeline.")
    return len((directory / "events.jsonl").read_bytes().splitlines())


async def run(root: Path, mode: str, binaries: Path, rows: int) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FINTHESIS_PROJECT_ROOT", str(root))
        patch.setenv(
            "PLAYWRIGHT_BROWSERS_PATH",
            os.environ.get(
                "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright")
            ),
        )
        patch.setenv("HOME", str(root))
        # Desktop GPU caches can flush after the viewer has exited.
        patch.setenv("XDG_CACHE_HOME", str(root.parent / "cache"))
        install_archives(patch, rows)
        await prepare(root, binaries, mode == "headless")
        launch = asyncio.create_subprocess_exec
        terminal = monitor._terminal
        frames: dict[str, asyncio.Task[int]] = {}

        def timed_terminal(preference: str) -> list[str]:
            prefix = terminal(preference)
            return [*prefix, *timer(root, "observer")] if prefix else []

        async def timed(*args: str, **kwargs: Any) -> asyncio.subprocess.Process:
            if "--result-file" not in args and not (
                "--job" in args and "--run" in args
            ):
                return await launch(*args, **kwargs)
            stage = (
                "convert"
                if "--run" in args
                else "normalize"
                if "--batch" in args
                else "merge"
            )
            child = await launch(*timer(root, stage), *args, **kwargs)
            if directory := (kwargs.get("env") or {}).get("FINTHESIS_MONITOR_DIR"):
                frames[stage] = asyncio.create_task(
                    count_frames(Path(directory), child)
                )
            return child

        patch.setattr(asyncio, "create_subprocess_exec", timed)
        patch.setattr(monitor, "_terminal", timed_terminal)
        updates = 0
        browser_seconds = None
        if mode in ("browser", "both"):
            updates, browser_seconds = await browser(root, mode == "both")
        else:
            api = Workflows.open(project_root=root, testing=True)
            recipe = api.load("pipeline", "benchmark")
            result = (
                await recipe.run(monitor="terminal")
                if mode == "native"
                else await recipe.run()
            )
            result.require_success()
        stages = {stage: measure(root, stage) for stage in STAGES}
        counts = {stage: await task for stage, task in frames.items()}
        observer = None
        if mode in ("native", "both"):
            if not all(counts.get(stage) for stage in STAGES):
                raise RuntimeError(
                    f"Native display did not receive all three stages: {counts}"
                )
            # The terminal is an independent process. Wait for GNU time to
            # flush its report after the observer sees the final status.
            for _ in range(100):
                if (root / "observer").read_text().strip():
                    break
                await asyncio.sleep(0.05)
            else:
                raise TimeoutError("The native observer did not shut down.")
            observer = measure(root, "observer")
        duration = round(sum(s["wall_s"] for s in stages.values()), 2)
        return {
            "mode": mode,
            "pipeline_events": verify_pipeline(root, rows),
            "rows": rows * 6,
            "wall_s": duration,
            "rows_per_s": round(rows * 6 / duration),
            "cpu_s": round(sum(s["cpu_s"] for s in stages.values()), 2),
            "max_rss_kib": max(s["rss_kib"] for s in stages.values()),
            "browser_updates": updates,
            "browser_operation_s": browser_seconds,
            "native_frames": counts,
            "observer": observer,
            "stages": stages,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", type=Path, required=True)
    parser.add_argument("--monitor", type=Path, required=True)
    parser.add_argument("--modes", choices=MODES, nargs="+", default=MODES)
    parser.add_argument("--rows", type=int, default=25_000, help="Records per archive")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    if args.rows < 1000 or args.repeat < 1:
        parser.error("Use at least 1,000 records per archive and one repeat.")
    for directory, enabled in ((args.headless, False), (args.monitor, True)):
        usage = subprocess.check_output([directory / "finthesis-normalize", "--help"])
        if (b"--tui" in usage) != enabled:
            parser.error(f"Unexpected monitor-tui support in {directory}.")
    for stage in STAGES:
        name = f"finthesis-{stage}"
        if checksum(args.headless / name) == checksum(args.monitor / name):
            parser.error(
                f"Expected separate feature-on and feature-off builds of {name}."
            )
    directory = ROOT / ".bin/monitors/bench"
    directory.mkdir(parents=True, exist_ok=True)
    for trial in range(args.repeat):
        for mode in args.modes:
            binaries = args.headless if mode == "headless" else args.monitor
            with (
                tempfile.TemporaryDirectory(dir=directory) as path,
                database_environment(testing=True),
            ):
                result = asyncio.run(run(Path(path), mode, binaries, args.rows))
                print(json.dumps({"trial": trial + 1, **result}), flush=True)


if __name__ == "__main__":
    main()
