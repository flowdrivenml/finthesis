"""Acquisition commands using managed configuration names."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge.cli.main import main

_VALID_DOCUMENT = """
version = 1

[interval]
start = 2026-09-01T00:00:00Z
end = 2026-09-03T00:00:00Z

[[requests]]
exchange = "bybit"
instrument_type = "spot"
market_category = "spot"
data_type = "trades"

[requests.scope]
kind = "instrument"
identifier = "BTCUSDT"
"""


def _run(workspace: Path, *arguments: str) -> int:
    return main(["--project-root", str(workspace), *arguments])


def test_new_preserves_an_existing_configuration(
    workspace: Path,
    request_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original = request_file.read_bytes()

    result = _run(workspace, "--json", "acquisition", "new", "request")
    captured = capsys.readouterr()

    assert result == 2
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["message"]
    assert request_file.read_bytes() == original
