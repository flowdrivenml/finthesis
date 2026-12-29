"""Notebook cells that read what the sources with their own page sent.

Each gives: the helper it needs, the helper's name, the variable, the name of its day,
the code, and the reading alone.
"""

from __future__ import annotations

import textwrap
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..targets import MORE_NAMES, SourceTarget
from . import deribit, kalshi, massive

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
    rows = []
    # A file of trades is named and dated by its trading day.
    for path in files_of(folder, day):
        rows += json.loads(path.read_text()).get("results") or []
    if not rows:
        raise ValueError(f"There is nothing from Massive for these days in {folder}.")
    return pl.from_dicts(rows, infer_schema_length=None)'''

_KALSHI = '''def kalshi_files(folder):
    """The answers Kalshi sent for one market: its own description, and the rest."""
    market, answers = {}, []
    for path in files_of(folder):
        answer = json.loads(path.read_text())
        if path.name.startswith("market."):
            # The one with a result is the newest.
            if not market.get("result"):
                market = answer["market"]
        else:
            answers.append(answer)
    return market, answers


def kalshi_bars(folder):
    """Bars with the price and the best bid and ask at their end, exactly as written."""
    rows = {}
    for answer in kalshi_files(folder)[1]:
        for bar in answer.get("candlesticks") or []:
            # The newer and the older place name the same numbers differently.
            row = {"end": bar["end_period_ts"]}
            for column, part in (("price", "price"), ("bid", "yes_bid"), ("ask", "yes_ask")):
                found = bar.get(part) or {}
                row[column] = found.get("close_dollars", found.get("close"))
            row["volume"] = bar.get("volume_fp", bar.get("volume"))
            rows[row["end"]] = row
    text = dict.fromkeys(["price", "bid", "ask", "volume"], pl.String)
    return (
        pl.DataFrame(list(rows.values()), schema={"end": pl.Int64, **text})
        .with_columns(pl.col(*text).cast(pl.Decimal(38, 6)))
        .with_columns(
            time=pl.from_epoch("end", time_unit="s").dt.replace_time_zone("UTC"),
            spread=pl.col("ask") - pl.col("bid"),
        )
        .sort("end")
    )


def kalshi_trades(folder):
    """Every trade once, exactly as written."""
    rows = {}
    for answer in kalshi_files(folder)[1]:
        for trade in answer.get("trades") or []:
            rows[trade["trade_id"]] = {
                "trade_id": trade["trade_id"],
                "created_time": trade["created_time"],
                "price": trade.get("yes_price_dollars"),
                "count": trade.get("count_fp"),
                "taker_side": trade.get("taker_side"),
            }
    names = ["trade_id", "created_time", "price", "count", "taker_side"]
    return (
        pl.DataFrame(list(rows.values()), schema=dict.fromkeys(names, pl.String))
        .with_columns(
            pl.col("price", "count").cast(pl.Decimal(38, 6)),
            time=pl.col("created_time").str.to_datetime(time_zone="UTC"),
        )
        .sort("time", "trade_id")
    )


def kalshi_chart(frame, title):
    """The price over time; with bars also the spread between buying and selling."""
    import matplotlib.pyplot as plt

    both = "spread" in frame.columns
    figure, axes = plt.subplots(2 if both else 1, sharex=True, squeeze=False, figsize=(10, 6))
    top = axes[0][0]
    time = frame["time"].to_list()
    for column in ("price", "bid", "ask") if both else ("price",):
        top.step(time, frame[column].cast(pl.Float64).to_list(), where="post", label=column)
    top.set_title(title)
    top.set_ylabel("dollars")
    top.legend()
    if both:
        axes[1][0].step(time, frame["spread"].cast(pl.Float64).to_list(), where="post")
        axes[1][0].set_ylabel("ask minus bid")
    figure.autofmt_xdate()
    return figure'''

_DERIBIT = '''def deribit_rows(folder, data, first, last):
    """Deribit's answers as they were sent, for these UTC days, with a ``time`` column."""
    start = datetime(first.year, first.month, first.day, tzinfo=UTC)
    end = datetime(last.year, last.month, last.day, tzinfo=UTC) + timedelta(days=1)
    paths = {}
    for number in range((last - first).days + 1):
        try:
            paths.update(dict.fromkeys(files_of(folder, first + timedelta(days=number))))
        except ValueError:
            continue
    rows = []
    for path in paths:
        result = json.loads(path.read_text())["result"]
        if data == "trades":
            rows += result["trades"]
        elif data.startswith("bars"):
            names = ["ticks", "open", "high", "low", "close", "volume", "cost"]
            found = zip(*(result.get(name) or [] for name in names))
            rows += [dict(zip(["timestamp", *names[1:]], row)) for row in found]
        elif data == "funding":
            rows += result
        elif data == "dvol":
            columns = ["timestamp", "open", "high", "low", "close"]
            rows += [dict(zip(columns, row)) for row in result.get("data") or []]
        else:
            for row in result.get("data") or []:
                moment = datetime.fromisoformat(row["date"] + "T00:00+00:00")
                rows.append(row | {"timestamp": int(moment.timestamp()) * 1000})
    if not rows:
        return pl.DataFrame()
    frame = pl.DataFrame(rows, infer_schema_length=None, strict=False)
    moment = pl.from_epoch("timestamp", time_unit="ms").dt.replace_time_zone("UTC")
    frame = frame.with_columns(time=moment).filter(
        pl.col("time").is_between(start, end, closed="left")
    )
    # A trade or a row that two answers both hold is one.
    key = "trade_id" if data == "trades" else "timestamp"
    return frame.unique(key, keep="last").sort("trade_seq" if data == "trades" else "timestamp")'''


def _deribit(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str, str]:
    # Trades are large, so one day; everything else is all that was chosen.
    end = day_name if data == "trades" else f"date({last.year}, {last.month}, {last.day})"
    call = f"deribit_rows({str(folder)!r}, {data!r}, {day_name}, {end})"
    said = {
        "trades": "# price, amount, and the direction of the one who took the offer.",
        "funding": "# interest_1h and interest_8h are fractions: 0.0001 = 0.01 %.",
        "dvol": "# Deribit's volatility index, in percent a year, hour by hour.",
        "delivery": "# The price that contracts expiring that day were settled at.",
    }.get(data, "# Bars. volume is in the base coin, cost in the quote currency.")
    lines = [f"# {line}" for line in _comment(deribit.TERMS)]
    lines += [
        f"# {target.symbol}: {data}. Times are UTC.",
        said,
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {call}",
        f"{variable}.head()",
    ]
    return _DERIBIT, "deribit_rows", variable, day_name, "\n".join(lines), call


# The helpers, and the names each gives the other cells.
GIVEN = {
    _HOURS: ["recorded_hours"],
    _LIGHTER: ["lighter_day"],
    _KRAKEN: ["kraken_trades"],
    _HYPERLIQUID: ["hyperliquid_bytes"],
    _MASSIVE: ["massive_rows"],
    _KALSHI: ["kalshi_files", "kalshi_bars", "kalshi_trades", "kalshi_chart"],
    _DERIBIT: ["deribit_rows"],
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
) -> tuple[str, str, str, str, str, str]:
    day_name = f"day_{number}"
    variable = f"{data.replace('-', '_')}_{number}"
    if target.source == "kalshi":
        return _kalshi(target, data, folder, number, variable)
    if target.source == "deribit":
        return _deribit(target, data, folder, first, last, day_name, variable)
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
    read = f"recorded_hours({str(folder)!r}, {day_name}, {time!r})"
    lines = [
        f"# {MORE_NAMES[target.source]}'s recording of {exchange} {target.symbol}: {data}.",
        "# For your own research only. Do not share or publish this data.",
        columns,
        _UNITS,
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {read}",
        f"{variable}.head()",
    ]
    return _HOURS, "recorded_hours", variable, day_name, "\n".join(lines), read


def _comment(text: str) -> list[str]:
    """Lines short enough to read, with every address left whole."""
    return textwrap.wrap(text, 96, break_long_words=False, break_on_hyphens=False)


def _kalshi(
    target: SourceTarget, data: str, folder: Path, number: int, variable: str
) -> tuple[str, str, str, str, str, str]:
    market = f"market_{number}"
    said = _comment(kalshi.TERMS)
    read = "kalshi_trades" if data == "trades" else "kalshi_bars"
    call = f"{read}({str(folder)!r})"
    lines = [f"# {line}" for line in said]
    lines += [
        f"# {target.symbol}: {data}. A price of 0.56 means the market sees a chance of about 56%.",
        "# Kalshi charges fees on trades. They are not in these prices: count them before",
        "# you judge a strategy.",
        "# The spread needs bars; trades alone do not show it."
        if data == "trades"
        else "# spread: the best price to buy at less the best to sell at, when the bar ends.",
        f"{market} = kalshi_files({str(folder)!r})[0]",
        f"print({market}.get('title'), {market}.get('yes_sub_title'))",
        f"print('Closes', {market}.get('close_time'), "
        f"'Result:', {market}.get('result') or 'not over yet')",
        f"{variable} = {call}",
        f"figure_{number} = kalshi_chart({variable}, {market}.get('title') or {target.symbol!r})",
        f"figure_{number}",
    ]
    return _KALSHI, read, variable, market, "\n".join(lines), call


def _massive(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str, str]:
    said = _comment(massive.TERMS)
    where = repr(str(folder))
    lines = [f"# {line}" for line in said]
    lines += [f"# {target.symbol}: {data}. Times are New York time."]
    if data == "trades":
        read = [
            f"massive_rows({where}, {day_name}).with_columns(",
            '    time=pl.from_epoch("sip_timestamp", time_unit="ns")',
            '    .dt.replace_time_zone("UTC")',
            '    .dt.convert_time_zone("America/New_York")',
            ")",
        ]
        lines += ["# One trading day at a time: a busy stock has millions of trades."]
    else:
        adjusted = "adjusted for splits" if "-split" in data else "as traded"
        lines += [
            f"# Bars {adjusted}. t: when the bar starts. o h l c: prices. v: volume.",
            "# A time without a trade has no bar. A trading day starts at 9 PM the evening",
            "# before from 7 December 2026, so trading_day is the time three hours later.",
        ]
        read = [
            "(",
            f"    massive_rows({where})",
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
    call = "\n".join(read)
    lines += [f"{day_name} = date({first.year}, {first.month}, {first.day})"]
    lines += [f"{variable} = {call}"]
    lines.append(f"{variable}.head()")
    return _MASSIVE, "massive_rows", variable, day_name, "\n".join(lines), call


def _lighter(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str, str]:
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
    return _LIGHTER, "lighter_day", variable, day_name, "\n".join(lines), read + added


def _kraken(
    target: SourceTarget, folder: Path, first: date, last: date, day_name: str, variable: str
) -> tuple[str, str, str, str, str, str]:
    read = f"kraken_trades({str(folder)!r}, {day_name})"
    lines = [
        f"# Kraken spot, {target.symbol}: every trade. For your own use.",
        "# timestamp: seconds since 1970, UTC (time is the same). price: in the quote currency.",
        "# volume: in the base asset. type: b buy, s sell. order_type: m market, l limit.",
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
        f"{variable} = {read}",
        f"{variable}.head()",
    ]
    return _KRAKEN, "kraken_trades", variable, day_name, "\n".join(lines), read


def _hyperliquid(
    target: SourceTarget,
    data: str,
    folder: Path,
    first: date,
    last: date,
    day_name: str,
    variable: str,
) -> tuple[str, str, str, str, str, str]:
    lines = [
        f"# Hyperliquid, {target.symbol}: {data}. Its own files, unpacked here as they are.",
        "# Hyperliquid does not document their columns. Times are UTC.",
    ]
    read = f"hyperliquid_bytes({str(folder)!r}, {day_name})"
    lines += [
        f"# Downloaded {first} to {last}. Change the day to load another.",
        f"{day_name} = date({first.year}, {first.month}, {first.day})",
    ]
    call = f"pl.read_ndjson({read})"
    if data == "order-book":
        lines += [
            "# One file is one hour of one coin: add a number to read a later hour.",
            f"{variable} = {call}",
        ]
    elif data == "trades":
        lines += [
            f"# Every coin is in here, not only {target.symbol}. One file is one part of the day.",
            f"{variable} = {call}",
        ]
    else:
        call = f"pl.read_csv({read})"
        lines += [
            "# The day's file holds every coin, with funding and open interest together.",
            f"{variable} = {call}",
            f'if "coin" in {variable}.columns:',
            f'    {variable} = {variable}.filter(pl.col("coin") == {target.symbol!r})',
        ]
        only = f'table.filter(pl.col("coin") == {target.symbol!r})'
        call = f'(lambda table: {only} if "coin" in table.columns else table)({call})'
    lines.append(f"{variable}.head()")
    return _HYPERLIQUID, "hyperliquid_bytes", variable, day_name, "\n".join(lines), call
