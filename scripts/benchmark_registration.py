"""Measure registration on disposable testing registries using managed release binaries."""

from __future__ import annotations

import argparse
import asyncio
import bisect
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
import pytest

from forge.catalog.models import Instrument, Specification
from forge.catalog.service import add
from forge.datasets import registration
from forge.historical.archives.storage import files
from forge.historical.engine import managed, process
from forge.historical.normalization import datasets
from forge.historical.pipelines.service import PipelineRun
from forge.shared.database.connection import database_environment
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.sqlite import AsyncConnection
from forge.shared.database.testing import testing_connection, testing_dsn
from forge.tests.integration.cli.test_acquisition_execution import install_http
from forge.workflows import Workflows

START = datetime(2026, 11, 19, tzinfo=UTC)
SYMBOLS = ("BTCUSDT", "BTCUSDC")
STAGES = ("normalize", "merge", "convert")


def archives(count: int) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for offset, symbol in enumerate(SYMBOLS):
        stamp = int(START.timestamp()) * 1000 + offset + 10_000
        csv = "id,timestamp,price,volume,side,rpi\n" + "".join(
            f"{i + 1},{stamp + i * 10 + 2},200,3,buy,0\n" for i in range(count * 56)
        )
        result[f"{symbol}-{START.date()}.csv.gz"] = gzip.compress(csv.encode(), mtime=0)
        changes = "".join(
            json.dumps(
                {
                    "topic": f"orderbook.50.{symbol}",
                    "ts": stamp + i * 10,
                    "cts": stamp + i * 10,
                    "type": "snapshot" if not i else "delta",
                    "data": {
                        "s": symbol,
                        "a": [["202", str(i + 1)]],
                        "b": [["198", "1"]] if not i else [],
                        "u": i + 1,
                        "seq": i + 1,
                    },
                }
            )
            + "\n"
            for i in range(count * 50 - 1)
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr(zipfile.ZipInfo("depth.data", (2026, 11, 19, 0, 0, 0)), changes)
        result[f"{START.date()}_{symbol}_ob50.data.zip"] = buf.getvalue()
    return result


async def prepare(root: Path, source: Path, binaries: Path) -> None:
    (root / "forge").mkdir()
    (root / "forge/pyproject.toml").touch()
    (root / "engine").mkdir()
    folder = root / ".bin"
    folder.mkdir()
    for executable in ["manifest.json", *(f"finthesis-{stage}" for stage in STAGES)]:
        shutil.copy2(binaries / executable, folder / executable)
    config = root / "data/.config/engine"
    shutil.copytree(source / "data/.config/engine/normalize", config / "normalize")
    for stage in (*STAGES, "pipeline"):
        runtime = "publication" if stage in ("merge", "convert") else stage
        contents = (source / f"scripts/install/runtime/{runtime}.toml").read_text()
        if stage == "normalize":
            contents = contents.replace("67108864", "4096").replace("536870912", "4096")
        (config / f"{stage}.toml").write_text(contents)
    migrate_testing_database(project_root=root)
    async with testing_connection(testing_dsn(root)) as connection:
        for symbol in SYMBOLS:
            await add(
                connection,
                Instrument(
                    exchange="bybit",
                    instrument_type="spot",
                    market_category="spot",
                    symbol=symbol,
                    base_asset="BTC",
                    quote_asset=symbol[3:],
                ),
            )
            await add(
                connection,
                Specification(
                    instrument=f"bybit.spot.spot.{symbol}",
                    quantity_type="base",
                    tick_size=Decimal("0.01"),
                    valid_from=START,
                    valid_to=START + timedelta(days=1),
                    provenance="Bounded registration benchmark",
                ),
            )
    library = root / "data/.config/workflows/data_engineering/pipeline"
    library.mkdir(parents=True)
    recipe = f"""version = 2
[interval]
start = {START.isoformat()}
end = {(START + timedelta(days=1)).isoformat()}
[merge]
timeline_ordering = "chronological"
[convert]
target_quote = "USDT"
max_staleness_ns = 60000000000
"""
    for symbol in SYMBOLS:
        for kind in ("trades", "order_book_l2"):
            if kind == "order_book_l2" and symbol != SYMBOLS[0]:
                continue
            recipe += f"""[[requests]]
exchange = "bybit"
instrument_type = "spot"
market_category = "spot"
data_type = "{kind}"
scope = {{ kind = "instrument", identifier = "{symbol}" }}
"""
    (library / "benchmark.toml").write_text(recipe)


def payload(path: str) -> str | None:
    if path.endswith(".parquet"):
        return "parquet"
    if "/data/raw/" in path and path.removesuffix(".part").endswith((".csv.gz", ".zip")):
        return "archive"
    return None


class Probe:
    """Observe one sequential pipeline using its real Engine and database boundaries."""

    def __init__(self) -> None:
        self.phase = "setup"
        self.labels: list[tuple[int, str]] = []
        self.metrics: dict[str, float] = defaultdict(int)
        self.pending: dict[int, tuple[float, float]] = {}
        self.interrupt = False
        self.post = ""
        self.engine_end = 0.0

    def mark(self, phase: str) -> None:
        self.phase = phase
        self.labels.append((time.time_ns() // 1000, phase))

    @staticmethod
    def rss() -> int:
        return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")

    async def memory(self) -> None:
        while True:
            if self.post:
                rss = self.rss()
                key = self.phase + ".rss"
                self.metrics[key] = max(self.metrics[key], rss)
            await asyncio.sleep(0.005)

    def install(self, patch: pytest.MonkeyPatch) -> None:
        original_transition = PipelineRun.transition
        original_sql = AsyncConnection[Any].execute
        original_supervise = process.supervise
        original_checksum = managed.checksum
        original_fingerprint = files.fingerprint

        def transition(run: PipelineRun, name: str, phase: str, state: str, **values: Any) -> None:
            if name != self.post:
                self.post = ""
                self.mark(name + "." + phase)
            original_transition(run, name, phase, state, **values)
            if state != "running":
                self.post = ""
                self.mark("between")

        async def supervise(argv: list[str], *args: Any, **kwargs: Any) -> Any:
            execute = "--result-file" in argv or ("--job" in argv and "--run" in argv)
            start = perf_counter()
            result = await original_supervise(argv, *args, **kwargs)
            if execute:
                self.post = (
                    "convert" if "--run" in argv else "normalize" if "--batch" in argv else "merge"
                )
                self.engine_end = perf_counter()
                self.metrics[self.post + ".engine_s"] += self.engine_end - start
                self.mark(self.post + ".post")
            return result

        async def sql(
            connection: AsyncConnection[Any], query: str, *args: Any, **kwargs: Any
        ) -> Any:
            key = id(connection)
            start = perf_counter()
            if query == "COMMIT" and key in self.pending and self.interrupt:
                n = await (
                    await original_sql(connection, "SELECT count(*) FROM historical_datasets")
                ).fetchone()
                if n and n[0]:
                    self.interrupt = False
                    # Simulate interruption after the inserts, before SQLite commit.
                    await original_sql(connection, "ROLLBACK")
                    raise asyncio.CancelledError
            result = await original_sql(connection, query, *args, **kwargs)
            end = perf_counter()
            if self.post and (
                query == "BEGIN IMMEDIATE"
                or query.lstrip().startswith("UPDATE historical_resolved_work")
            ):
                self.metrics.setdefault(self.phase + ".prewrite_s", start - self.engine_end)
                if query.lstrip().startswith("UPDATE historical_resolved_work"):
                    self.metrics[self.phase + ".index_s"] += end - start
            if query == "BEGIN IMMEDIATE" and self.post:
                self.pending[key] = (start, end)
            if query in ("COMMIT", "ROLLBACK") and key in self.pending:
                requested, acquired = self.pending.pop(key)
                self.metrics[self.phase + ".wait_s"] += acquired - requested
                self.metrics[self.phase + ".transaction_s"] += end - acquired
                self.metrics[self.phase + ".commit_s"] += end - start
                self.metrics[self.phase + ".transactions"] += 1
            return result

        def checksum(path: Path) -> str:
            if kind := payload(str(path)):
                self.metrics[f"{self.phase}.hash_{kind}"] += 1
            return original_checksum(path)

        def fingerprint(path: Path) -> tuple[int, str]:
            if kind := payload(str(path)):
                self.metrics[f"{self.phase}.hash_{kind}"] += 1
            return original_fingerprint(path)

        def timed_async(function: Callable[..., Any], metric: str) -> Callable[..., Any]:
            async def wrapped(*args: Any, **kwargs: Any) -> Any:
                start = perf_counter()
                try:
                    return await function(*args, **kwargs)
                finally:
                    self.metrics[f"{self.phase}.{metric}_s"] += perf_counter() - start

            return wrapped

        def timed_sync(function: Callable[..., Any]) -> Callable[..., Any]:
            def wrapped(*args: Any, **kwargs: Any) -> Any:
                start = perf_counter()
                try:
                    return function(*args, **kwargs)
                finally:
                    self.metrics[f"{self.phase}.metadata_s"] += perf_counter() - start

            return wrapped

        # The baseline resolved metadata inside the writer and scanned merge rows
        # before registration. The revised path constructs plans before BEGIN.
        register = datasets.register_verified
        if prepare_metadata := getattr(datasets, "_prepare", None):
            patch.setattr(datasets, "_prepare", timed_async(prepare_metadata, "metadata"))
        else:
            for name in ("raw_link_map", "dataset_inputs"):
                patch.setattr(datasets, name, timed_async(getattr(datasets, name), "metadata"))
            for name in ("file_summaries", "merged_file_memberships"):
                patch.setattr(registration, name, timed_sync(getattr(registration, name)))

        popen = subprocess.Popen

        def count_process(args: Sequence[str], *a: Any, **kw: Any) -> subprocess.Popen[Any]:
            if isinstance(args, (list, tuple)) and any(
                flag in args for flag in ("--validate-batch", "--validate-job", "--validate")
            ):
                self.metrics[self.phase + ".preflights"] += 1
            if isinstance(args, (list, tuple)) and any(
                flag in args
                for flag in (
                    "--validate-dataset",
                    "--verify-sha256",
                    "--verify-publication",
                    "--verify-conversion",
                    "--verify-legacy-conversion",
                )
            ):
                self.metrics[self.phase + ".extra_verifiers"] += 1
            return popen(args, *a, **kw)

        patch.setattr(subprocess, "Popen", count_process)
        patch.setattr(PipelineRun, "transition", transition)
        patch.setattr(AsyncConnection, "execute", sql)
        for name, module in tuple(sys.modules.items()):
            # Several workflow modules import the same function by name.
            if name.startswith("forge.") and module:
                if vars(module).get("register_verified") is register:
                    patch.setattr(module, "register_verified", timed_async(register, "register"))
                if vars(module).get("fingerprint") is original_fingerprint:
                    patch.setattr(module, "fingerprint", fingerprint)
                if vars(module).get("checksum") is original_checksum:
                    patch.setattr(module, "checksum", checksum)
                if vars(module).get("supervise") is original_supervise:
                    patch.setattr(module, "supervise", supervise)

    def report(self) -> dict[str, Any]:
        self.mark("end")
        for (start, name), (end, _) in pairwise(self.labels):
            self.metrics[name + ".s"] += (end - start) / 1e6
        return {"stats": dict(self.metrics), "labels": self.labels.copy()}


async def run(
    root: Path, source: Path, binaries: Path, count: int, recovery: bool
) -> dict[str, Any]:
    payloads = archives(count)

    def reply(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/"):
            symbol = path.split("/")[-2]
            filename = (
                f"{START.date()}_{symbol}_ob50.data.zip"
                if path.startswith("/orderbook/")
                else f"{symbol}-{START.date()}.csv.gz"
            )
            return httpx.Response(
                200, text=f'<pre><a href=../>../</a><a href="{filename}">archive</a></pre>'
            )
        return httpx.Response(200, stream=httpx.ByteStream(payloads[path.split("/")[-1]]))

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(root))
        patch.setenv("FINTHESIS_PROJECT_ROOT", str(root))
        install_http(patch, reply)
        await prepare(root, source, binaries)
        ft = Workflows.open(project_root=root, testing=True)
        probe = Probe()
        probe.install(patch)
        probe.interrupt = recovery
        sample = asyncio.create_task(probe.memory())
        records: dict[str, Any] = {}
        try:
            for label in ("interrupt", "resume") if recovery else ("fresh", "reuse"):
                probe.post = ""
                probe.pending.clear()
                probe.labels.clear()
                probe.metrics.clear()
                probe.mark("start")
                started = perf_counter()
                outcome = None
                if label == "resume":
                    (folder,) = (root / "data/runs").glob("pipeline-*")
                    outcome = await ft.resume(folder.name)
                else:
                    try:
                        outcome = await ft.load("pipeline", "benchmark").run()
                    except asyncio.CancelledError:
                        if label != "interrupt":
                            raise
                records[label] = probe.report()
                stats = records[label]["stats"]
                stats["wall_s"] = perf_counter() - started
                if label == "interrupt":
                    if probe.interrupt:
                        raise AssertionError("Registration interruption was not reached")
                    continue
                assert outcome is not None
                outcome.require_success()
                stages = outcome.report["stages"]
                stats["normalized_files"] = len(stages["normalize"]["primary_file_ids"])
                if stats["normalized_files"] != count * 4:
                    raise RuntimeError(f"Unexpected output shape {stats['normalized_files']}")
                if label == "reuse":
                    assert all(stages[name]["result"]["disposition"] == "reused" for name in STAGES)
                if label == "resume":
                    assert "normalize.engine_s" not in stats
                async with testing_connection(testing_dsn(root)) as c:
                    row = await (
                        await c.execute("SELECT COUNT(*) FROM historical_dataset_inputs")
                    ).fetchone()
                    assert row
                    stats["contributors"] = row[0]
                    rows = await (
                        await c.execute(
                            "SELECT COUNT(*) FROM historical_datasets WHERE operation='normalize' GROUP BY publication_id"
                        )
                    ).fetchall()
                    stats["publication_sizes"] = sorted(row[0] for row in rows)
                    if len(rows) != 2:
                        raise AssertionError("Expected two normalized publications")
                    row = await (
                        await c.execute("SELECT COUNT(*) FROM historical_datasets")
                    ).fetchone()
                    assert row and row[0] == stats["normalized_files"] + len(
                        stages["merge"]["primary_file_ids"]
                    )
                assert stages["convert"]["state"] == "complete"
        finally:
            sample.cancel()
            with suppress(asyncio.CancelledError):
                await sample
        return records


TRACE = "open,openat,openat2,execve,clone,clone3,fork,vfork,mmap,read,pread64,preadv,readv,preadv2,sendfile,splice,copy_file_range"


def window_lookup(records: dict[str, Any]) -> Callable[[int], tuple[dict[str, Any], str] | None]:
    timeline = [
        (stamp, case, phase) for case, data in records.items() for stamp, phase in data["labels"]
    ]
    times = [item[0] for item in timeline]

    def locate(stamp: int) -> tuple[dict[str, Any], str] | None:
        index = bisect.bisect_right(times, stamp) - 1
        if index < 0:
            return None
        _, case, phase = timeline[index]
        return None if phase == "end" else (records[case]["stats"], phase)

    return locate


def digest_frames(binary: Path) -> range:
    """Map the Rust SHA-256 loop to the ELF file offsets reported by strace."""
    symbols = subprocess.check_output(["nm", "-SC", binary], text=True)
    (symbol,) = (line for line in symbols.splitlines() if line.endswith("::checksums::hash_file"))
    address, size = (int(value, 16) for value in symbol.split()[:2])
    headers = subprocess.check_output(["readelf", "-Wl", binary], text=True)
    for row in headers.splitlines():
        if row.lstrip().startswith("LOAD "):
            offset, start, _, length = (int(value, 16) for value in row.split()[1:5])
            if start <= address < start + length:
                first = address - start + offset
                return range(first, first + size)
    raise RuntimeError(f"No executable segment for the checksum loop in {binary.name}")


def account_hashes(folder: Path, binaries: Path, records: dict[str, Any]) -> None:
    """Count EOF reads from the shared Rust digest loop in a separate stack trace."""
    frames = {
        f"finthesis-{stage}": digest_frames(binaries / f"finthesis-{stage}") for stage in STAGES
    }
    locate = window_lookup(records)
    for path in folder.glob("trace.*"):
        with path.open(errors="replace") as stream:
            kind = None
            stamp = 0
            for line in stream:
                if not line.startswith(" >"):
                    kind = None
                    if line.rstrip().endswith("= 0") and (
                        match := re.match(r"(\S+) read\(\d+<([^<>]+)>", line)
                    ):
                        kind = payload(match[2])
                        stamp = int(match[1].replace(".", ""))
                elif kind and (frame := re.search(r"/(finthesis-\w+)\(.*\) \[(0x\w+)\]", line)):
                    if int(frame[2], 16) in frames[frame[1]]:
                        if window := locate(stamp):
                            stats, phase = window
                            key = f"{phase}.rust.{kind}.hashes"
                            stats[key] = stats.get(key, 0) + 1
                        kind = None
    if not any(".rust.parquet.hashes" in key for data in records.values() for key in data["stats"]):
        raise RuntimeError("No checksum stack frames captured. Check the Engine build and strace.")


def account(folder: Path, records: dict[str, Any]) -> None:
    """Identify Rust descendants and attribute kernel reads to recorded phase boundaries."""
    traces = list(folder.glob("trace.*"))
    parents: dict[int, int] = {}
    owners: dict[int, str] = {}
    for path in traces:
        pid = int(path.suffix[1:])
        with path.open(errors="replace") as stream:
            for line in stream:
                if "execve(" in line and line.rstrip().endswith("= 0"):
                    owners[pid] = (
                        "rust"
                        if Path(line.split('"')[1]).name
                        in {f"finthesis-{stage}" for stage in STAGES}
                        else "python"
                    )
                elif child := re.match(r"^\S+ (?:clone3?|v?fork)\(.* = (\d+)$", line):
                    parents[int(child[1])] = pid
    locate = window_lookup(records)
    for path in traces:
        pid = int(path.suffix[1:])
        while pid not in owners:
            pid = parents[pid]
        side = owners[pid]
        with path.open(errors="replace") as stream:
            for line in stream:
                if "/data/" not in line or not (
                    fd := re.search(r"\d+<([^<>]+\.(?:parquet|csv\.gz|zip)(?:\.part)?)>", line)
                ):
                    continue
                kind = payload(fd[1])
                if not kind:
                    continue
                stamp, call = line.split(" ", 1)
                window = locate(int(stamp.replace(".", "")))
                if not window:
                    continue
                stats, phase = window
                if call.startswith("open"):
                    if not ("O_RDONLY" in call or "O_RDWR" in call) or " = -" in call:
                        continue
                    metric = "opens"
                    value = 1
                elif call.startswith(("read", "pread")):
                    returned = call.rsplit(" = ", 1)[-1].strip()
                    if returned.startswith("-"):
                        continue
                    value = int(returned)
                    metric = "bytes"
                else:
                    raise RuntimeError("Unaccounted payload I/O " + call.split("(")[0])
                key = f"{phase}.{side}.{kind}.{metric}"
                stats[key] = stats.get(key, 0) + value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binaries", type=Path, required=True)
    parser.add_argument(
        "--count",
        type=int,
        choices=(19, 110),
        default=19,
        help="Scale (one fourth the primary file count)",
    )
    parser.add_argument("--recovery", action="store_true")
    tracing = parser.add_mutually_exclusive_group()
    tracing.add_argument(
        "--trace-hashes",
        action="store_true",
        help="Count Rust SHA-256 passes using strace with libunwind and unstripped binaries",
    )
    tracing.add_argument(
        "--trace", action="store_true", help="Linux strace I/O pass. Do not compare traced timings."
    )
    parser.add_argument(
        "--assert-boundary",
        action="store_true",
        help="Require zero Python market data reads outside acquisition",
    )
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    source = Path.cwd()
    if not Path(managed.__file__).resolve().is_relative_to(source / "forge"):
        parser.error("Use a development checkout and set PYTHONPATH to its root")
    if args.assert_boundary and (not args.trace or args.recovery):
        parser.error("--assert-boundary requires a traced ordinary run")
    folder = source / ".bin/registration"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as path, database_environment(testing=True):
        if (args.trace or args.trace_hashes) and not args.child:
            command = [
                "strace",
                "-ff",
                "-qq",
                "-y",
                "-s",
                "0",
                "-ttt",
                *(["-k", "--stack-trace-frame-limit=8"] if args.trace_hashes else []),
                "-e",
                "trace=read" if args.trace_hashes else "trace=" + TRACE,
                "-o",
                str(Path(path) / "trace"),
                sys.executable,
                *sys.argv,
                "--child",
            ]
            records = json.loads(subprocess.check_output(command))
            if args.trace_hashes:
                account_hashes(Path(path), args.binaries, records)
            else:
                account(Path(path), records)
        else:
            records = asyncio.run(run(Path(path), source, args.binaries, args.count, args.recovery))
        if not args.child:
            for record in records.values():
                del record["labels"]
            if args.assert_boundary:
                values = records["fresh"]["stats"]
                for stage in STAGES:
                    if not values.get(stage + ".engine_s"):
                        raise AssertionError("Missing execution")
                if values["contributors"] != values["normalized_files"]:
                    raise AssertionError("Incomplete merge lineage for the single output file")
                if any(key.endswith(".post.extra_verifiers") and n for key, n in values.items()):
                    raise AssertionError("A verifier ran after successful Engine execution")
                if not any(".rust.parquet.bytes" in key and n for key, n in values.items()):
                    raise AssertionError("No Rust Parquet reads captured")
                if any(
                    ".python." in key and not key.startswith("acquire.") and n
                    for key, n in values.items()
                ):
                    raise AssertionError("Python reopened market data outside acquisition")
        print(json.dumps(records))


if __name__ == "__main__":
    main()
