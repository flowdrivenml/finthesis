"""What a crypto product follows, only as far as its exchange says so."""

# The exchange's field, then its value and what that means in words.
_STOCK, _ETF, _INDEX = "a stock", "an ETF", "an index"
_PAIR, _GOODS, _METAL = "a currency pair", "a commodity", "a metal"
_SAID: dict[str, tuple[str, dict[str, str]]] = {
    "binance": (
        "underlyingType",
        {
            **dict.fromkeys(
                ("EQUITY", "CN_EQUITY", "HK_EQUITY", "KR_EQUITY", "TW_EQUITY"), _STOCK
            ),
            "COMMODITY": _GOODS,
            "INDEX": _INDEX,
            "FX": _PAIR,
        },
    ),
    "bitget": (
        "instrumentType",
        {"stock": _STOCK, "etf": _ETF, "index": _INDEX, "fx": _PAIR, "metal": _METAL,
         "energy": _GOODS},
    ),
    "bybit": (
        "symbolType",
        {"stock": _STOCK, "xstocks": _STOCK, "ETF": _ETF, "commodity": _GOODS, "forex": _PAIR},
    ),
    "okx": ("instCategory", {"3": _STOCK, "4": _GOODS, "5": _PAIR, "6": "a bond"}),
    "gateio": (
        "contract_type",
        {"stocks": _STOCK, "forex": _PAIR, "indices": _INDEX, "metals": _METAL,
         "commodities": _GOODS},
    ),
    "deribit": (
        "underlying_type",
        {"equity": _STOCK, "equity_etf": _ETF, "commodity": _GOODS},
    ),
}  # fmt: skip


def follows(exchange: str, record: dict[str, str]) -> str | None:
    """Such as "a stock", or None. Never guessed from a name."""
    if exchange not in _SAID:
        return None
    field, words = _SAID[exchange]
    return words.get(record.get(field, ""))
