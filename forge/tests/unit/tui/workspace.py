"""Offline inspection in the real workspace shell."""

import asyncio
from pathlib import Path

from rich.console import Console

from forge.shared.config.models import AppSettings
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext
from forge.tui.app import ForgeApp


def workspace(root: Path) -> ForgeApp:
    context = ApplicationContext(
        AppSettings(), ProjectPaths(root, root / "data"), None, Console(), Console(), True
    )
    app = ForgeApp(context)
    app.initial_area = "Lab"
    return app


async def settled(app: ForgeApp) -> None:
    async with asyncio.timeout(5):
        for worker in tuple(app.workers):
            if worker.group == "query":
                await worker.wait()


def snapshot(root: Path) -> dict[Path, int]:
    return {p: p.stat().st_mtime_ns for p in root.rglob("*")}
