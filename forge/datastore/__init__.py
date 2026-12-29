"""The new data registry and canonical formats.

from forge.datastore import data
trades = data("binance/btcusdt-perp/trades")  # a Polars LazyFrame
"""

from .reading import data
from .results import save_result

__all__ = ["data", "save_result"]
