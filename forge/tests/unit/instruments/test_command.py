"""`ft instruments` reads the saved list and never contacts an exchange."""

import json
from pathlib import Path

import httpx
import pytest

from forge.cli.main import main

from .exchange_answers import run


@pytest.mark.asyncio
async def test_list_and_show(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    await run(tmp_path / "data", "bybit")

    async def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("Reading must not contact an exchange.")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_network)
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge" / "pyproject.toml").write_text("")
    (tmp_path / "engine").mkdir()
    root = ["--project-root", str(tmp_path), "--json", "instruments"]

    def output(*arguments: str) -> object:
        assert main([*root, *arguments]) == 0
        return json.loads(capsys.readouterr().out)

    found = output("list", "--search", "BTC", "--exchange", "bybit", "--type", "perpetual")
    assert isinstance(found, dict) and found["total"] >= 2
    shown = output("show", "bybit", "linear", "BTCUSDT")
    assert isinstance(shown, dict) and shown["current"]["symbol"] == "BTCUSDT"
    assert shown["everything"]["priceFilter"]["tickSize"] == "0.10"


def test_what_a_detail_means(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge" / "pyproject.toml").write_text("")
    (tmp_path / "engine").mkdir()
    command = ["--project-root", str(tmp_path), "instruments", "details", "trailing", "stop"]
    assert main(command) == 0
    output = capsys.readouterr().out
    assert "Trailing stop\n" in output and "allowTrailingStop" in output
