"""Asks one exchange for its list through CCXT, inside the environment that has CCXT.

Run as a program: ``python -I ccxt_worker.py <exchange> <answer file> <seconds>``.
It runs on that environment's Python, so it imports nothing of FinThesis.
Only ``fetch_markets`` is called: no prices, no trades and no keys.
"""

# CCXT is not installed beside FinThesis, so it cannot be type-checked here.
# pyright: basic, reportMissingImports=false

import json
import signal
import sys

FIELDS = (
    "id", "type", "linear", "inverse", "base", "quote", "settle", "active", "created",
    "expiry", "strike", "optionType", "contract", "contractSize", "maker", "taker", "info",
)  # fmt: skip


def markets(name: str) -> dict[str, object]:
    import ccxt

    exchange = getattr(ccxt, name)({"enableRateLimit": True, "timeout": 30000})
    exchange.number = str  # keep numbers exactly as the exchange sent them
    exchange.quoteJsonNumbers = True
    # CCXT's rate limiter multiplies by the request cost, so that one number is
    # turned back into a float after asking for text numbers.
    cost = exchange.calculate_rate_limiter_cost
    exchange.calculate_rate_limiter_cost = lambda *args: float(cost(*args))
    found = []
    for market in exchange.fetch_markets():
        kept = {key: market.get(key) for key in FIELDS}
        precision = market.get("precision") or {}
        limits = market.get("limits") or {}
        kept["price_precision"] = precision.get("price")
        kept["amount_precision"] = precision.get("amount")
        kept["smallest_amount"] = (limits.get("amount") or {}).get("min")
        kept["smallest_cost"] = (limits.get("cost") or {}).get("min")
        kept["max_leverage"] = (limits.get("leverage") or {}).get("max")
        found.append(kept)
    modes = {
        ccxt.TICK_SIZE: "tick",
        ccxt.DECIMAL_PLACES: "places",
        ccxt.SIGNIFICANT_DIGITS: "digits",
    }
    return {
        "version": ccxt.__version__,
        "name": getattr(exchange, "name", name),
        "precision": modes.get(exchange.precisionMode),
        "markets": found,
    }


def main() -> None:
    name, answer, seconds = sys.argv[1:]
    # If Studio disappears, this still ends.
    signal.alarm(int(seconds))
    try:
        result = markets(name)
    except Exception as error:  # noqa: BLE001 -- every failure is reported as an answer
        result = {"error": type(error).__name__, "message": str(error)[:500]}
    with open(answer, "w", encoding="utf-8") as file:
        json.dump(result, file, default=str)


if __name__ == "__main__":
    main()
