"""An environment with a stand-in CCXT, so that exchanges can be added without the network."""

from pathlib import Path

from forge.shared.paths import ProjectPaths
from forge.tests.unit.instruments.fake_ccxt import FakeCcxt, market

root = Path.home() / "empty checkout"
fake = FakeCcxt(ProjectPaths(root, root / "data"))
fake.answer("kraken", market("BTC/USDT"), name="Kraken")
fake.answer("zonda", **{"raise": "AuthenticationError"})
