"""Four days of trades with two missing between them, fetched from invented sources."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import invented_sources

from forge.datastore.store import Store
from forge.getdata.jobs import GetJob, GetPart, Queue
from forge.getdata.targets import DataTarget
from forge.lab import projects
from forge.startup.context import build_context

context = build_context(project_root=Path.home() / "empty checkout", testing=True)
today = datetime.now(UTC).date()
target = DataTarget(
    source="binance",
    type="perpetual",
    category="linear",
    symbol="BTCUSDT",
    base="BTC",
    quote="USDT",
    settle="USDT",
)
queue = Queue(
    context.paths.data_root,
    lambda: Store(context.paths, testing=True),
    folder="downloads-seed",
    transport=httpx.MockTransport(invented_sources.answer),
)
part = GetPart(target=target, kind="trades", data="trades")
days = [today - timedelta(days=n) for n in (20, 19, 16, 15)]
queue.add(
    GetJob(
        source="binance",
        parts=[part],
        first=days[0],
        last=days[-1],
        only=[(day, day) for day in days],
        confirmed=True,
    )
)
queue.wait()
job = queue.jobs()[-1]
if job.state != "done":
    raise SystemExit(f"{job.state} {job.message} {[p.message for p in job.parts]}")
(Path.home() / "asked.txt").unlink()
print(projects.initialize(context.paths, "ideas").id)
