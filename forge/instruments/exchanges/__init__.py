"""One small file per exchange."""

from forge.instruments.exchanges.base import Exchange
from forge.instruments.exchanges.binance import BINANCE
from forge.instruments.exchanges.bitget import BITGET
from forge.instruments.exchanges.bybit import BYBIT
from forge.instruments.exchanges.deribit import DERIBIT
from forge.instruments.exchanges.gateio import GATEIO
from forge.instruments.exchanges.hyperliquid import HYPERLIQUID
from forge.instruments.exchanges.okx import OKX

ADAPTERS: dict[str, Exchange] = {
    exchange.name: exchange
    for exchange in (BINANCE, BYBIT, OKX, BITGET, GATEIO, HYPERLIQUID, DERIBIT)
}
