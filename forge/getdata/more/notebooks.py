"""Notebook cells that read what the sources with their own page sent.

Each gives: the helper it needs, the helper's name, the variable and the code.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ..targets import MORE_NAMES, SourceTarget

_HOURS = '''def recorded_hours(folder, day, time):
    """CryptoHFTData's hour files of one UTC day, with a ``time`` column in UTC added."""
    frames = [pl.read_parquet(path) for path in files_of(folder, day)]
    frame = pl.concat(frames, how="diagonal_relaxed").sort("received_time")
    # Most exchanges count milliseconds; a few count nanoseconds.
    largest = frame[time].max()
    unit = "ms" if largest < 10**14 else "us" if largest < 10**17 else "ns"
    return frame.with_columns(
        time=pl.from_epoch(time, time_unit=unit).dt.replace_time_zone("UTC")
    )'''

# The helpers, and the names each gives the other cells.
GIVEN = {_HOURS: ["recorded_hours"]}

_UNITS = (
    "# Numbers are written as text to keep every digit: pl.col(\"price\").cast(pl.Float64).\n"
    "# Sizes are in the base coin on most exchanges; OKX counts contracts, BitMEX its own units.\n"
    "# received_time: nanoseconds, when CryptoHFTData received the row. time: added here, UTC."
)
_COLUMNS = {
    "liquidations": (
        "event_time",
        "# side SELL: a long position was closed; BUY: a short one. quantity, price,\n"
        "# average_price, filled_quantity, order_type, order_status: as the exchange sent them.\n"
        "# Binance and Aster publish at most one a second, so totals are a lower limit.\n"
        "# Bybit and OKX give the bankruptcy price, not the price filled.",
    ),
    "trades": (
        "trade_time",
        "# price, quantity, trade_id. is_buyer_maker true: the seller was the aggressor.",
    ),
    "order-book": (
        "event_time",
        "# event_type snapshot: a whole book, update: a change. side bid or ask, price,\n"
        "# quantity (0 removes the level), and update ids for finding gaps. Keep their order.",
    ),
    "funding": (
        "event_time",
        "# mark_price and index_price in the quote currency. funding_rate is a fraction for\n"
        "# each funding period: 0.0001 = 0.01 %. next_funding_time: when it is paid.",
    ),
    "open-interest": (
        "timestamp",
        "# sum_open_interest: in the exchange's unit. sum_open_interest_value: in the quote\n"
        "# currency, where known.",
    ),
}


def cell(
    target: SourceTarget, data: str, folder: Path, first: date, last: date, number: int
) -> tuple[str, str, str, str, str]:
    day_name = f"day_{number}"
    variable = f"{data.replace('-', '_')}_{number}"
    time, columns = _COLUMNS[data]
    exchange = target.venue.replace("_", " ")
    lines = [
        f"# {MORE_NAMES[target.source]}'s recording of {exchange} {target.symbol}: {data}.",
        "# For your own research only. Do not share or publish this data.",
        columns,
        _UNITS,
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = recorded_hours({str(folder)!r}, {day_name}, {time!r})",
        f"{variable}.head()",
    ]
    return _HOURS, "recorded_hours", variable, day_name, "\n".join(lines)
