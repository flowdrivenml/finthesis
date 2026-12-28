"""My data opens Massive's and Kalshi's data with their rules still on it."""

import textwrap
from pathlib import Path

import pytest

from forge.getdata import notebook
from forge.getdata.more import kalshi, massive
from forge.studio.my_dataset import reads_as

from .more_sources import run
from .test_kalshi import MARCH_2, MARKET, Kalshi, ready
from .test_massive import MARCH_2 as DAY
from .test_massive import STOCK, Massive
from .test_massive import ready as massive_ready


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(massive, "PACE", 1000.0)


def comments(text: str) -> str:
    return " ".join(line[2:] for line in text.splitlines() if line.startswith("# "))


def said(terms: str) -> str:
    return " ".join(textwrap.wrap(terms, 96, break_long_words=False, break_on_hyphens=False))


def test_a_kalshi_market_is_read_with_its_rule(tmp_path: Path) -> None:
    ctx = ready(tmp_path, Kalshi())
    run(ctx, MARKET, "trades", MARCH_2, MARCH_2)
    name = MARKET.dataset("trades")
    assert reads_as(ctx.data.load(name, "raw")) == (MARKET, "trades")

    folder = ctx.data.folder("raw", name)
    source = notebook.Source(MARKET, folder, MARCH_2, MARCH_2, "trades")
    code, variable, function = notebook.loader(source, "")
    assert said(kalshi.TERMS) in comments(code)
    assert f"def {function}():" in code
    names: dict[str, object] = {}
    exec(code, names)
    assert len(names[variable])  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("data", ["trades", "bars-1m"])
def test_massive_data_is_read_with_its_rules(tmp_path: Path, data: str) -> None:
    ctx = massive_ready(tmp_path, Massive())
    run(ctx, STOCK, data, DAY, DAY)
    name = STOCK.dataset(data)
    assert reads_as(ctx.data.load(name, "raw")) == (STOCK, data)

    source = notebook.Source(STOCK, ctx.data.folder("raw", name), DAY, DAY, data)
    code, variable, _ = notebook.loader(source, "")
    assert said(massive.TERMS) in comments(code)
    names: dict[str, object] = {}
    exec(code, names)
    assert len(names[variable])  # pyright: ignore[reportArgumentType]
