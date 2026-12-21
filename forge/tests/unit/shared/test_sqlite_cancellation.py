"""Cancellation must outlive the connection it is closing."""

import asyncio
import sqlite3
from pathlib import Path

import pytest

from forge.shared.database import sqlite


@pytest.mark.asyncio
async def test_cancel_during_registry_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop = asyncio.get_running_loop()
    closed = asyncio.Event()
    owner: asyncio.Task[None]

    class Closing(sqlite3.Connection):
        def close(self) -> None:
            super().close()
            loop.call_soon_threadsafe(owner.cancel)
            loop.call_soon_threadsafe(closed.set)

    def connect(path: Path, *, mode: str) -> sqlite3.Connection:
        return sqlite3.connect(path, factory=Closing, check_same_thread=False)

    monkeypatch.setattr(sqlite, "open_database", connect)

    async def finish() -> None:
        async with sqlite.open_registry_file(tmp_path / "test.sqlite3") as connection:
            await connection.execute("SELECT 1")

    owner = asyncio.create_task(finish())
    with pytest.raises(asyncio.CancelledError):
        await owner
    assert closed.is_set()
