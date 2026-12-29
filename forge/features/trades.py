"""Explicit conversion from individual trades to Spectra ticks."""

from collections.abc import Iterable
from decimal import Decimal
from typing import Any


def _units(value: object, scale: int) -> int:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError("Expected positive decimal price and base quantity.")
    numerator, denominator = value.as_integer_ratio()
    units, remainder = divmod(numerator * 10**scale, denominator)
    if remainder or units >= 2**63:
        raise ValueError("Amount is not exactly representable at the requested scale.")
    return units


def individual_trades(
    batches: Iterable[Any],
    *,
    stream: str,
    price_scale: int,
    quantity_scale: int,
    sampling: str,
    threshold: int,
) -> dict[str, Any]:
    """Use only when the feed records individual executions with aggressor side.

    ``batches`` are Arrow batches of one stream's trades on the event clock.
    """
    if any(type(s) is not int or not 0 <= s <= 18 for s in (price_scale, quantity_scale)):
        raise ValueError("Expected decimal scales from 0 to 18.")
    if type(threshold) is not int or not 0 < threshold < 2**64:
        raise ValueError("Expected a positive u64 sampling threshold.")
    trades: list[dict[str, Any]] = []
    for batch in batches:
        for row in batch.to_pylist():
            if len(trades) >= 65_536:
                raise ValueError("Narrow the trades to at most 65,536.")
            trade = row.get("trade", row)
            if (
                row.get("stream_id") != stream
                or trade is None
                or trade.get("side") not in ("buy", "sell")
            ):
                raise ValueError("Expected one stream and a known aggressor side.")
            trades.append(
                {
                    "time_ns": row["event_timestamp_ns"],
                    "price": _units(trade["price"], price_scale),
                    "quantity": _units(trade.get("quantity_base"), quantity_scale),
                    "side": trade["side"],
                }
            )
    return {
        "version": 1,
        "stream": stream,
        "price_scale": price_scale,
        "quantity_scale": quantity_scale,
        "sampling": sampling,
        "threshold": threshold,
        "trades": trades,
    }
