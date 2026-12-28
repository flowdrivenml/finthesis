"""Shared helpers for the sources with their own page. Invented data only."""

import asyncio
from datetime import date
from pathlib import Path

import httpx

from forge.datastore.store import Store
from forge.getdata import engine, more
from forge.getdata.jobs import GetJob, GetPart, Queue
from forge.getdata.more.base import Context
from forge.getdata.more.keys import Keys
from forge.getdata.targets import SourceTarget
from forge.shared.config.models import HttpSettings
from forge.shared.paths import ProjectPaths

from .test_engine import workspace

TODAY = date(2026, 3, 10)
FAST = HttpSettings(requests_per_second=1000, max_attempts=1)


def no_keys() -> Keys:
    """Never the person's own password store."""
    return Keys(lambda source: None)


def context(
    root: Path, transport: httpx.MockTransport | httpx.BaseTransport, **more_: object
) -> Context:
    if (root / "forge").exists():
        data, data_root = Store(ProjectPaths(root, root / "data"), testing=True), root / "data"
    else:
        data, data_root = workspace(root)
    values: dict[str, object] = {"settings": FAST, "today": TODAY, **more_}
    return Context(data, data_root, "downloads", transport=transport, **values)  # pyright: ignore[reportArgumentType]


def run(ctx: Context, target: SourceTarget, data: str, first: date, last: date) -> engine.Progress:
    ctx.progress = engine.Progress()
    asyncio.run(more.SOURCES[target.source].run(ctx, target, data, first, last))
    return ctx.progress


def queue(ctx: Context, **more_: object) -> Queue:
    return Queue(
        ctx.data_root,
        lambda: ctx.data,
        transport=ctx.transport,
        keys=no_keys(),
        settings=FAST,
        **{"today": TODAY, **more_},  # pyright: ignore[reportArgumentType]
    )


def job(target: SourceTarget, data: str, first: date, last: date, **more_: object) -> GetJob:
    return GetJob.model_validate(
        {
            "source": target.source,
            "parts": [
                GetPart(target=target, kind="bars" if data.startswith("bars") else data, data=data)
            ],  # pyright: ignore[reportArgumentType]
            "first": first,
            "last": last,
            **more_,
        }
    )


def paths_of(ctx: Context, name: str) -> list[Path]:
    return [Path(str(f["path"])) for f in engine.held_files(ctx.data, name)]
