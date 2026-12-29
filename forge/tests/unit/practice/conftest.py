from __future__ import annotations

import socket
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from forge.practice.service import Practice


class Clock:
    """The person's local time, moved by hand."""

    def __init__(self, start: str = "2026-03-01 09:00", zone: str = "Europe/Berlin") -> None:
        self.now = datetime.fromisoformat(start).replace(tzinfo=ZoneInfo(zone))

    def __call__(self) -> datetime:
        return self.now

    def days(self, count: int) -> None:
        self.now += timedelta(days=count)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stage one works with the network off: any connection fails the test."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("Practice tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def practice(tmp_path: Path, clock: Clock) -> Practice:
    return Practice(tmp_path, clock=clock)
