"""Notebook cells that read what the sources with their own page sent.

Each gives: the helper it needs, the helper's name, the variable and the code.
"""

from __future__ import annotations

import textwrap
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..targets import MORE_NAMES, SourceTarget
from . import massive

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

_LIGHTER = '''def lighter_day(folder, day, column, value):
    """One market's rows from Lighter's file of one UTC day, which holds every market."""
    (path,) = files_of(folder, day)
    return pl.scan_parquet(path).filter(pl.col(column) == value).collect()'''

_KRAKEN = '''def kraken_trades(folder, day):
    """One UTC day of trades: from Kraken's CSV, or from its saved Trades answers."""
    text = ["price", "volume", "type", "order_type", "misc"]
    columns = ["timestamp", *text, "trade_id"]
    types = {c: pl.String for c in text} | {"timestamp": pl.Float64, "trade_id": pl.Int64}
    start = datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()
    frames = []
    for path in files_of(folder, day):
        if path.name.endswith(".jsonl"):
            rows = [
                [float(r[2]), r[0], r[1], r[3], r[4], r[5], r[6]]
                for line in path.read_text().splitlines()
                for key, found in json.loads(line)["result"].items()
                if key != "last"
                for r in found
            ]
            frame = pl.DataFrame(rows, schema={c: types[c] for c in columns}, orient="row").lazy()
        else:
            frame = pl.scan_csv(path, schema_overrides=types)
        inside = pl.col("timestamp").is_between(start, start + 86_400, closed="left")
        frames.append(frame.filter(inside).select(columns).collect())
    return (
        pl.concat(frames)
        .unique("trade_id", keep="first")
        .sort("trade_id")
        .with_columns(
            time=pl.from_epoch((pl.col("timestamp") * 1e6).cast(pl.Int64), time_unit="us")
            .dt.replace_time_zone("UTC"),
            price=pl.col("price").cast(pl.Float64),
            volume=pl.col("volume").cast(pl.Float64),
        )
    )'''

_HYPERLIQUID = '''def hyperliquid_bytes(folder, day, number=0):
    """One of Hyperliquid's files of a UTC day, unpacked. number counts them from the first."""
    import pyarrow

    path = files_of(folder, day)[number]
    with pyarrow.input_stream(str(path), compression="lz4") as unpacked:
        return unpacked.read()'''

_MASSIVE = '''def massive_rows(folder, day=None):
    """Massive's saved answers. day, for trades, picks the answers of one trading day."""
    folder = Path(folder)
    dataset = json.loads((folder / "dataset.json").read_text())
    latest = max(dataset["versions"], key=lambda version: version["version"])
    rows = []
    for file in sorted(latest["files"], key=lambda file: file.get("key") or file["path"]):
        if day is None or (file.get("key") or "").startswith(f"{day}_"):
            rows += json.loads((folder / file["path"]).read_text()).get("results") or []
    if not rows:
        raise ValueError(f"There is nothing from Massive for these days in {folder}.")
    return pl.from_dicts(rows, infer_schema_length=None)'''

# The helpers, and the names each gives the other cells.
GIVEN = {
    _HOURS: ["recorded_hours"],
    _LIGHTER: ["lighter_day"],
    _KRAKEN: ["kraken_trades"],
    _HYPERLIQUID: ["hyperliquid_bytes"],
    _MASSIVE: ["massive_rows"],
}

_UNITS = (
    '# Numbers are written as text to keep every digit: pl.col("price").cast(pl.Float64).\n'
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
    if target.source == "massive":
        return _massive(target, data, folder, first, last, day_name, variable)
    if target.source == "hyperliquid":
        return _hyperliquid(target, data, folder, first, last, day_name, variable)
    if target.source == "kraken":
        return _kraken(target, folder, first, last, day_name, variable)
    if target.source == "lighter":
        return _lighter(target, data, folder, first, last, day_name, variable)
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


def _massive(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str]:
    said = textwrap.wrap(massive.TERMS.replace(" https://", "\nhttps://"), 96)
    lines = [f"# {line}" for line in said]
    lines += [f"# {target.symbol}: {data}. Times are New York time."]
    if data == "trades":
        lines += [
            "# One trading day at a time: a busy stock has millions of trades.",
            f"{day_name} = date({first.year}, {first.month}, {first.day})",
            f"{variable} = massive_rows({str(folder)!r}, {day_name}).with_columns(",
            '    time=pl.from_epoch("sip_timestamp", time_unit="ns")',
            '    .dt.replace_time_zone("UTC")',
            '    .dt.convert_time_zone("America/New_York")',
            ")",
        ]
    else:
        adjusted = "adjusted for splits" if data.endswith("-split") else "as traded"
        lines += [
            f"# Bars {adjusted}. t: when the bar starts. o h l c: prices. v: volume.",
            "# A time without a trade has no bar. A trading day starts at 9 PM the evening",
            "# before from 7 December 2026, so trading_day is the time three hours later.",
            f"{day_name} = date({first.year}, {first.month}, {first.day})",
            f"{variable} = (",
            f"    massive_rows({str(folder)!r})",
            '    .unique("t", keep="last")',
            '    .sort("t")',
            "    .with_columns(",
            '        time=pl.from_epoch("t", time_unit="ms")',
            '        .dt.replace_time_zone("UTC")',
            '        .dt.convert_time_zone("America/New_York")',
            "    )",
            '    .with_columns(trading_day=pl.col("time").dt.offset_by("3h").dt.date())',
            f'    .filter(pl.col("trading_day").is_between({day_name}, '
            f"date({last.year}, {last.month}, {last.day})))",
            ")",
        ]
    lines.append(f"{variable}.head()")
    return _MASSIVE, "massive_rows", variable, day_name, "\n".join(lines)


def _lighter(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str]:
    lines = [
        f"# Lighter {target.venue}, {target.symbol}: {data}. For your own research only.",
    ]
    where = f"{str(folder)!r}, {day_name}"
    if data == "trades":
        price = -Decimal(target.price_step or "1").adjusted()
        size = -Decimal(target.size_step or "1").adjusted()
        lines += [
            "# Lighter does not document these columns. timestamp is read as milliseconds, UTC.",
            f"# This market is market_id {target.number}. price and size are whole numbers: the",
            f"# market list gives {price} price and {size} size decimals, used for the two",
            "# columns added here (rounded floats; the whole numbers stay exact).",
            "# Check them against a price you know.",
        ]
        read = f'lighter_day({where}, "market_id", {target.number})'
        added = (
            ".with_columns(\n"
            '    time=pl.from_epoch("timestamp", time_unit="ms").dt.replace_time_zone("UTC"),\n'
            f'    price_scaled=pl.col("price") / 10**{price},\n'
            f'    size_scaled=pl.col("size") / 10**{size},\n'
            ")"
        )
    else:
        lines += [
            "# hour: the start of the hour, UTC; the reading is taken at its end.",
            "# open_interest in the base asset; mark_price; open_interest_usd is the two multiplied.",
        ]
        read, added = f'lighter_day({where}, "symbol", {target.symbol!r})', ""
    lines += [
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {read}{added}",
        f"{variable}.head()",
    ]
    return _LIGHTER, "lighter_day", variable, day_name, "\n".join(lines)


def _kraken(
    target: SourceTarget, folder: Path, first: date, last: date, day_name: str, variable: str
) -> tuple[str, str, str, str, str]:
    lines = [
        f"# Kraken spot, {target.symbol}: every trade. For your own use.",
        "# timestamp: seconds since 1970, UTC (time is the same). price: in the quote currency.",
        "# volume: in the base asset. type: b buy, s sell. order_type: m market, l limit.",
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = kraken_trades({str(folder)!r}, {day_name})",
        f"{variable}.head()",
    ]
    return _KRAKEN, "kraken_trades", variable, day_name, "\n".join(lines)


def _hyperliquid(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str]:
    lines = [
        f"# Hyperliquid, {target.symbol}: {data}. Its own files, unpacked here as they are.",
        "# Hyperliquid does not document their columns. Times are UTC.",
    ]
    read = f"hyperliquid_bytes({str(folder)!r}, {day_name})"
    lines += [
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
    ]
    if data == "order-book":
        lines += [
            "# One file is one hour of one coin: add a number to read a later hour.",
            f"{variable} = pl.read_ndjson({read})",
        ]
    elif data == "trades":
        lines += [
            f"# Every coin is in here, not only {target.symbol}. One file is one part of the day.",
            f"{variable} = pl.read_ndjson({read})",
        ]
    else:
        lines += [
            "# The day's file holds every coin, with funding and open interest together.",
            f"{variable} = pl.read_csv({read})",
            f'if "coin" in {variable}.columns:',
            f'    {variable} = {variable}.filter(pl.col("coin") == {target.symbol!r})',
        ]
    lines.append(f"{variable}.head()")
    return _HYPERLIQUID, "hyperliquid_bytes", variable, day_name, "\n".join(lines)
