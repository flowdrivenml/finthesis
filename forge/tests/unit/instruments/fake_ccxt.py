"""A small stand-in for CCXT in a real environment of its own, with recorded answers.

The worker, its process and its limits are the real ones. Nothing uses the network.
"""

import json
import venv
from pathlib import Path
from uuid import uuid4

from forge.shared.paths import ProjectPaths

VERSION = "4.5.99"
_NAMES = (
    "aster", "binance", "binanceus", "bingx", "bitfinex", "bybit", "bybiteu", "coinbase", "gate", "kalshi",
    "kraken", "krakenfutures", "kucoin", "kucoinfutures", "myokx", "okx", "okxus", "zonda",
)  # fmt: skip
_PACKAGE = f"""
import json, os, pathlib, time

__version__ = "{VERSION}"
exchanges = {list(_NAMES)!r}
DECIMAL_PLACES, SIGNIFICANT_DIGITS, TICK_SIZE = 2, 3, 4
_answers = pathlib.Path(__file__).with_name("answers.json")


class _Exchange:
    def __init__(self, name, config):
        self.id = self.name = name
        self.number = float
        self.quoteJsonNumbers = False
        self.calculate_rate_limiter_cost = lambda *args: 1
        answer = json.loads(_answers.read_text())[name]
        self.answer = answer
        self.name = answer.get("name", name.title())
        self.precisionMode = answer.get("mode", TICK_SIZE)

    def fetch_markets(self):
        assert self.number is str and self.quoteJsonNumbers
        assert isinstance(self.calculate_rate_limiter_cost(), float)
        if "crash" in self.answer:
            os._exit(self.answer["crash"])
        if "sleep" in self.answer:
            time.sleep(self.answer["sleep"])
        if "raise" in self.answer:
            raise type(self.answer["raise"], (Exception,), {{}})(self.answer.get("message", ""))
        return self.answer["markets"]


def __getattr__(name):
    if name in exchanges:
        return lambda config=None: _Exchange(name, config)
    raise AttributeError(name)
"""


class FakeCcxt:
    """An environment named ``research`` with the stand-in installed."""

    def __init__(self, paths: ProjectPaths, name: str = "research") -> None:
        self.id, revision = str(uuid4()), str(uuid4())
        root = paths.root / ".install" / "research-envs"
        folder = root / self.id / revision
        venv.create(folder, with_pip=False, symlinks=True)
        (root / f"{self.id}.json").write_text(
            json.dumps(
                {
                    "id": self.id,
                    "name": name,
                    "revision": revision,
                    "modified": 1,
                    "size": 1,
                    "lock": {"python": "3.13", "packages": [], "requested": []},
                }
            )
        )
        site = next(folder.glob("lib/python*/site-packages"))
        (site / f"ccxt-{VERSION}.dist-info").mkdir()
        (site / "ccxt").mkdir()
        (site / "ccxt" / "__init__.py").write_text(_PACKAGE)
        self.answers = site / "ccxt" / "answers.json"
        self.saved: dict[str, object] = {}

    def answer(self, exchange: str, *markets: object, **other: object) -> None:
        self.saved[exchange] = {"markets": list(markets), **other}
        self.answers.write_text(json.dumps(self.saved))


def market(symbol: str, kind: str = "spot", **changes: object) -> dict[str, object]:
    """One market as ``fetch_markets`` returns it, numbers as text."""
    base = symbol.split("/")[0].split("-")[0]
    found: dict[str, object] = {
        "id": symbol.replace("/", ""),
        "symbol": symbol,
        "type": kind,
        "linear": None if kind == "spot" else True,
        "inverse": None if kind == "spot" else False,
        "base": base,
        "quote": "USDT",
        "settle": None if kind == "spot" else "USDT",
        "active": True,
        "contract": kind != "spot",
        "contractSize": None if kind == "spot" else "0.001",
        "precision": {"price": "0.01", "amount": "0.000000000000000001"},
        "limits": {"amount": {"min": "0.0001"}, "cost": {"min": "5"}, "leverage": {"max": "50"}},
        "maker": "0.001",
        "taker": "0.002",
        "info": {"symbol": symbol.replace("/", ""), "last": "1", "maxLeverage": "50"},
    }
    return found | changes


def saved_root(paths: ProjectPaths) -> Path:
    return paths.data_root / "instruments" / "ccxt"
