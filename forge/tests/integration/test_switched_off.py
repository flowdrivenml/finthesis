"""Deribit stays off: not shown, not usable and never asked."""

import json
import subprocess
from pathlib import Path

import httpx
import pytest

from forge.getdata import catalogue, inside, more, openbb
from forge.instruments import store
from forge.instruments.exchanges import ADAPTERS
from forge.lab.news.service import News
from forge.shared import switched_off
from forge.shared.config.models import HttpSettings
from forge.shared.errors import FinThesisError
from forge.shared.http.configured import open_configured_http_client
from forge.studio import data_sources


def test_deribit_is_switched_off() -> None:
    assert switched_off.is_off("deribit") and switched_off.is_off("Deribit")


def test_nothing_shows_it(tmp_path: Path) -> None:
    listed = data_sources.catalogue()
    offered = catalogue.load()
    shown = json.dumps(
        [
            listed.model_dump(exclude={"types"}),
            offered.model_dump(),
            [list(more.SOURCES), list(ADAPTERS), store.shown(tmp_path)],
        ]
    )
    assert "deribit" not in shown.lower()
    assert "deribit" not in more.SOURCES and "deribit" not in ADAPTERS
    # Neither can it come back through CCXT or a search of OpenBB's calls.
    assert not store.choose(tmp_path, add=["deribit"]).exchanges
    call = openbb.OpenbbCall(call="deribit.options.chains", about="Options")
    assert not openbb.search((call,), "options")
    one = inside.Asked("deribit", "trades", "perpetual", "", "", "BTC", "USD")
    assert inside.describe(one) is None


def test_news_does_not_ask_it(tmp_path: Path) -> None:
    service = News(tmp_path)
    assert "deribit" not in [source.id for source in service.sources]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "url",
    [
        "https://www.deribit.com/api/v2/public/get_instruments",
        "https://history.deribit.com/api/v2/public/get_last_trades_by_instrument",
        "https://deribit.com./",
    ],
)
async def test_no_request_reaches_it(url: str) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Asked {request.url.host}")

    async with open_configured_http_client(
        HttpSettings(max_attempts=1), transport=httpx.MockTransport(never)
    ) as http:
        with pytest.raises(FinThesisError, match="switched off"):
            await http.get(url)
        with pytest.raises(FinThesisError, match="switched off"):
            async with http.stream(url):
                pass


def test_the_setting_is_in_git() -> None:
    """``.gitignore`` hides JSON files; a copy without this one would not start."""
    root = Path(__file__).resolve().parents[3]
    tracked = subprocess.run(
        ["git", "ls-files", "forge/shared/switched_off.json"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if tracked.returncode:
        pytest.skip("not a git checkout")
    assert tracked.stdout.strip()
