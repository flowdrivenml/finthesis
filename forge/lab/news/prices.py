"""Candles and price moves from the reader's own trade datasets. Nothing is downloaded."""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from importlib import import_module
from typing import Any

from pydantic import BaseModel

SECOND = 1_000_000_000
INTERVALS = (60, 300, 900, 3600, 4 * 3600, 86_400)
# About this many candles fit a small chart.
CANDLES = 120

# ``(symbol, start_ns, end_ns) -> (exchange, batches of event_timestamp_ns and price)``.
type Trades = Callable[[str, int, int], Iterable[tuple[str, Any]]]


class Candle(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float


def local_trades(root: str | None = None, data_root: str | None = None) -> Trades:
    """Trades in the datasets on this computer, one exchange series at a time."""

    def read(symbol: str, start: int, end: int) -> Iterable[tuple[str, Any]]:
        from forge.datasets.catalog import MarketData

        found = (
            MarketData(root=root, data_root=data_root)
            .discover()
            .find(data_type="trades", symbol=symbol, start=start, end=end)
        )
        for dataset in found:
            exchanges = {
                str((stream.identity or {}).get("exchange", ""))
                for stream in dataset.streams_by_key
                if stream.kind == "trades" and (stream.identity or {}).get("symbol") == symbol
            }
            for exchange in sorted(exchanges):
                rows = dataset.trades(symbol=symbol, exchange=exchange)
                for batch in rows.batches(
                    columns=["event_timestamp_ns", "price"], start=start, end=end
                ):
                    yield exchange, batch

    return read


def candles(batches: Iterable[Any], interval: int) -> list[Candle]:
    """Open, high, low and close per interval, whatever order the batches come in."""
    pl: Any = import_module("polars")
    pa: Any = import_module("pyarrow")
    pc: Any = import_module("pyarrow.compute")

    width = interval * SECOND
    parts: list[Any] = []
    for batch in batches:
        if not batch.num_rows:
            continue
        table = pa.table(
            {
                "t": batch.column("event_timestamp_ns"),
                # Drawing only; exact values stay in the dataset.
                "p": pc.cast(batch.column("price"), pa.float64(), safe=False),
            }
        )
        frame = pl.from_arrow(table)
        parts.append(
            frame.group_by((pl.col("t") // width * interval).alias("time")).agg(
                first=pl.col("t").min(),
                last=pl.col("t").max(),
                open=pl.col("p").sort_by("t").first(),
                high=pl.col("p").max(),
                low=pl.col("p").min(),
                close=pl.col("p").sort_by("t").last(),
            )
        )
    if not parts:
        return []
    whole = (
        pl.concat(parts)
        .group_by("time")
        .agg(
            open=pl.col("open").sort_by("first").first(),
            high=pl.col("high").max(),
            low=pl.col("low").min(),
            close=pl.col("close").sort_by("last").last(),
        )
        .sort("time")
    )
    return [Candle.model_validate(row) for row in whole.to_dicts()]


def series(
    trades: Trades, symbol: str, start: int, end: int, *, prefer: str = ""
) -> tuple[str, int, list[Candle]]:
    """``(exchange, interval seconds, candles)`` between two times in seconds."""
    interval = next((step for step in INTERVALS if (end - start) / step <= CANDLES), INTERVALS[-1])
    by_exchange: dict[str, list[Any]] = {}
    for exchange, batch in trades(symbol, start * SECOND, end * SECOND):
        by_exchange.setdefault(exchange, []).append(batch)
    if not by_exchange:
        return "", interval, []
    chosen = prefer if prefer in by_exchange else sorted(by_exchange)[0]
    return chosen, interval, candles(by_exchange[chosen], interval)


def seconds(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).timestamp())


def moves(
    events: Sequence[dict[str, Any]],
    time_column: str,
    *,
    hours: Sequence[int] = (1, 24),
    trades: Trades | None = None,
) -> list[dict[str, Any]]:
    """The price change after each event, where local trades cover it.

    An event with no trade within a minute of the start or of the end is left out
    of that column rather than filled from further away.
    """
    trades = trades or local_trades()
    result: list[dict[str, Any]] = []
    for event in events:
        moment = event.get(time_column)
        if moment is None:
            continue
        at = int(moment.timestamp())
        for market in event["markets"]:
            row: dict[str, Any] = {"market": market, "title": event["title"], "from": moment}
            exchange, _, first = series(trades, market, at, at + 60)
            if not first:
                continue
            row["exchange"] = exchange
            for span in hours:
                then = at + span * 3600
                _, _, later = series(trades, market, then, then + 60, prefer=exchange)
                row[f"after_{span}h_percent"] = (
                    (later[0].open / first[0].open - 1) * 100 if later else None
                )
            result.append(row)
    return result
