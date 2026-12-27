"""One small file per exchange."""

from forge.instruments.exchanges.base import Exchange
from forge.instruments.exchanges.bybit import BYBIT

ADAPTERS: dict[str, Exchange] = {exchange.name: exchange for exchange in (BYBIT,)}
