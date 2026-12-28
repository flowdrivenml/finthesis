"""Four small notebooks, each showing one idea, written for Marimo or Jupyter.

The code is our own and follows the public paper each notebook names. Nothing
here downloads anything, and nothing is advice on what to trade.
"""

import json
import os
from collections.abc import Sequence
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path

from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


@dataclass(frozen=True)
class Notebook:
    name: str
    # The dataset type in Get data's store that it reads, or "" for none.
    data: str
    # Text cells are Markdown, code cells run. ("md" | "code", source)
    cells: tuple[tuple[str, str], ...]


_RANDOM = Notebook(
    "random-strategies",
    "",
    (
        (
            "md",
            """# The best of 200 random strategies

**Where the idea comes from:** David H. Bailey and Marcos López de Prado,
*The Deflated Sharpe Ratio* (2014), https://doi.org/10.3905/jpm.2014.40.5.094.
The code is FinThesis's own. All data is made up here; nothing is downloaded.

Every strategy below is a coin toss. None can know anything. Watch how good the
best one looks anyway.""",
        ),
        (
            "code",
            """from statistics import NormalDist

import matplotlib.pyplot as plt
import numpy as np

STRATEGIES, DAYS = 200, 1000
rng = np.random.default_rng(7)
market = rng.normal(0.0, 0.01, DAYS)  # daily price changes with no pattern
positions = rng.choice([-1.0, 1.0], (STRATEGIES, DAYS))  # long or short by coin toss
returns = positions * market
half = DAYS // 2""",
        ),
        (
            "code",
            """def sharpe(values):
    return values.mean(axis=-1) / values.std(axis=-1) * np.sqrt(365)


first, second = sharpe(returns[:, :half]), sharpe(returns[:, half:])
best = int(first.argmax())
plt.figure(figsize=(9, 3.5))
plt.plot(returns[best].cumsum())
plt.axvline(half, linestyle="--", color="grey")
plt.title("The winner of the first half, and what it did afterwards")
plt.xlabel("Day")
plt.ylabel("Sum of daily returns")
plt.show()""",
        ),
        (
            "code",
            """# How high would the best of N coin tosses be by luck alone?
gamma = 0.5772156649
normal = NormalDist()
luck = first.std() * (
    (1 - gamma) * normal.inv_cdf(1 - 1 / STRATEGIES)
    + gamma * normal.inv_cdf(1 - 1 / (STRATEGIES * np.e))
)
print(f"Best Sharpe ratio in the first half:  {first[best]:.2f}")
print(f"The same strategy in the second half: {second[best]:.2f}")
print(f"Expected best of {STRATEGIES} by luck alone:      {luck:.2f}")""",
        ),
        (
            "md",
            """## What this means

The winner looks like a real strategy in the first half. It is not: with 200
tries, a result this high turns up by luck. In the second half it is a coin
toss again, and what it earns there is chance too. Change the number in
`default_rng(7)` and compare a few runs.

So a good backtest says little until you know **how many ideas were tried** to
find it. Count them, including the ones you threw away.""",
        ),
    ),
)

# Shared by the three notebooks that read files Get data downloaded. __STORE__ is
# replaced with the person's own data folder when the notebook is made.
_FILES = '''import gzip
import io
import json
import zipfile
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import polars as pl

STORE = Path(__STORE__)


def datasets(kind):
    """Datasets of one kind, such as trades, with the most files first."""
    found = []
    for manifest in (STORE / "raw").rglob("dataset.json"):
        about = json.loads(manifest.read_text())
        if about.get("type") == kind:
            latest = max(about["versions"], key=lambda version: version["version"])
            files = sorted(latest["files"], key=lambda f: (f.get("start_time") or 0, f["path"]))
            found.append((manifest.parent, about, files))
    if not found:
        raise ValueError(f"There is no {kind} data yet. Download it with Get data first.")
    return sorted(found, key=lambda one: -len(one[2]))


def table(path, columns):
    """One downloaded file. `columns` names files that have no heading row."""
    if path.suffix == ".parquet":
        return pl.read_parquet(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            raw = archive.read(archive.namelist()[0])
    else:
        raw = path.read_bytes()
        if path.suffix == ".gz":
            raw = gzip.decompress(raw)
    headed = not raw[:1].isdigit()
    return pl.read_csv(
        io.BytesIO(raw),
        has_header=headed,
        new_columns=None if headed else columns[: raw.split(b"\\n", 1)[0].count(b",") + 1],
        infer_schema_length=None,
    )


def first_of(frame, *names):
    for name in names:
        if name in frame.columns:
            return name
    raise ValueError(f"This file has none of the columns {names}: {frame.columns}")'''

_BARS = '''BAR = ["open_time", "open", "high", "low", "close", "volume", "close_time",
       "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]


def daily_closes(folder, files):
    """One closing price a day, oldest first."""
    parts = []
    for file in files:
        frame = table(folder / file["path"], BAR)
        time = first_of(frame, "open_time", "timestamp", "start_time", "ts")
        parts.append(frame.select(pl.col(time).alias("time"), pl.col("close").cast(pl.Float64)))
    bars = pl.concat(parts, how="vertical_relaxed")
    if bars["time"].dtype == pl.String and not bars["time"][0].isdigit():
        day = pl.col("time").str.to_datetime(time_zone="UTC").dt.date()
    else:
        # Sources count in seconds, milliseconds or microseconds.
        number = pl.col("time").cast(pl.Int64)
        top = bars.select(number.max()).item()
        scale = 1000 if top < 1e11 else 1 if top < 1e14 else 0.001
        day = pl.from_epoch((number * scale).cast(pl.Int64), time_unit="ms").dt.date()
    return bars.with_columns(day.alias("day")).unique("day").sort("day")


folder, about, files = datasets("bars-1d")[0]
bars = daily_closes(folder, files)
symbol = about["markets"][0]["symbol"]
if bars.height < 250:
    raise ValueError(f"{symbol} has {bars.height} days. Get at least a year of daily bars.")
close = bars["close"].to_numpy()
change = np.diff(np.log(close))
print(f"{symbol} at {about['source']}: {bars.height} days, {bars['day'][0]} to {bars['day'][-1]}")'''

_VOLATILITY = Notebook(
    "volatility-comes-in-waves",
    "bars-1d",
    (
        (
            "md",
            """# Volatility comes in waves

**Where the idea comes from:** Robert F. Engle, *Autoregressive Conditional
Heteroscedasticity* (1982), https://doi.org/10.2307/1912773. The code is
FinThesis's own and is far simpler than the paper's model.

It reads the daily bars you downloaded with Get data.""",
        ),
        ("code", _FILES),
        ("code", _BARS),
        (
            "code",
            '''def alike(values, lag):
    """How alike a day is to the day `lag` days before: 0 is not at all."""
    return float(np.corrcoef(values[lag:], values[:-lag])[0, 1])


lags = range(1, 31)
size = np.abs(change)
shuffled = np.random.default_rng(1).permutation(size)
plt.figure(figsize=(9, 3.5))
plt.plot(lags, [alike(change, n) for n in lags], label="direction of the move")
plt.plot(lags, [alike(size, n) for n in lags], label="size of the move")
plt.plot(lags, [alike(shuffled, n) for n in lags], label="size, days in random order")
plt.axhline(0, color="grey", linewidth=0.8)
plt.xlabel("Days apart")
plt.ylabel("Correlation")
plt.legend()
plt.show()''',
        ),
        (
            "code",
            """# A running estimate that gives recent days more weight.
variance = np.empty_like(change)
variance[0] = change[:30].var()
for i in range(1, len(change)):
    variance[i] = 0.94 * variance[i - 1] + 0.06 * change[i - 1] ** 2
plt.figure(figsize=(9, 3.5))
plt.plot(bars["day"][1:], size, alpha=0.4, label="size of each day's move")
plt.plot(bars["day"][1:], np.sqrt(variance), label="estimate made the day before")
plt.legend()
plt.show()
print(f"Size of the move, one day apart:      {alike(size, 1):+.2f}")
print(f"Direction of the move, one day apart: {alike(change, 1):+.2f}")""",
        ),
        (
            "md",
            """## What this means

If the "size" line stays above the other two, big days tend to follow big days,
and quiet days follow quiet days. That part can be estimated. The direction of
the move usually cannot: its line stays near zero.

One market and one period prove nothing. Try other instruments.""",
        ),
    ),
)

_MOMENTUM = Notebook(
    "momentum-before-and-after-costs",
    "bars-1d",
    (
        (
            "md",
            """# Simple momentum, before and after costs

**Where the idea comes from:** Moskowitz, Ooi and Pedersen, *Time series
momentum* (2012), https://doi.org/10.1016/j.jfineco.2011.11.003, and Asness,
Moskowitz and Pedersen, *Value and Momentum Everywhere* (2013),
https://doi.org/10.1111/jofi.12021. The code is FinThesis's own, with one
market, so it is not a repeat of either paper.

The rule, chosen before looking: hold while the price is above where it was 90
days ago, otherwise hold nothing. It is an example to measure costs with, **not
a strategy to trade**.""",
        ),
        ("code", _FILES),
        ("code", _BARS),
        (
            "code",
            """LOOKBACK = 90
COST = 0.001  # of the amount traded: a fee and part of the spread. Try 0.003.

# Decide at one close, earn the next day's change.
held = np.where(close[LOOKBACK:-1] > close[: -LOOKBACK - 1], 1.0, 0.0)
moves = close[LOOKBACK + 1 :] / close[LOOKBACK:-1] - 1
traded = np.abs(np.diff(held, prepend=0.0))
before = held * moves
after = before - COST * traded
days = bars["day"][LOOKBACK + 1 :]
plt.figure(figsize=(9, 3.5))
for values, label in ((moves, "just holding"), (before, "rule, no costs"), (after, "rule, after costs")):
    plt.plot(days, np.cumprod(1 + values), label=label)
plt.ylabel("Value of 1")
plt.legend()
plt.show()""",
        ),
        (
            "code",
            """def yearly(values):
    return float(np.prod(1 + values) ** (365 / len(values)) - 1)


print(f"Trades made: {int(traded.sum())}")
print(f"Just holding, each year:      {yearly(moves):+.1%}")
print(f"Rule without costs, each year: {yearly(before):+.1%}")
print(f"Rule after costs, each year:   {yearly(after):+.1%}")""",
        ),
        (
            "md",
            """## What this means

The gap between the two rule lines is what trading costs take, and it grows with
every trade. Raise `COST` and see.

A good line here is one market, one period and one rule. It says nothing about
next year. Funding, borrowing, taxes and large orders are not included.""",
        ),
    ),
)

_SPREAD = Notebook(
    "spread-and-price-impact",
    "trades",
    (
        (
            "md",
            """# The spread, and how trades move the price

**Where the ideas come from:** Richard Roll, *A simple implicit measure of the
effective bid-ask spread* (1984), https://doi.org/10.1111/j.1540-6261.1984.tb03897.x,
and Albert S. Kyle, *Continuous Auctions and Insider Trading* (1985),
https://doi.org/10.2307/1913210. The code is FinThesis's own.

It reads one day of trades you downloaded with Get data.""",
        ),
        ("code", _FILES),
        (
            "code",
            """SPOT = ["trade_id", "price", "qty", "quote_qty", "time", "is_buyer_maker", "is_best_match"]

folder, about, files = datasets("trades")[0]
raw = table(folder / files[-1]["path"], SPOT)
time = first_of(raw, "time", "created_time", "timestamp", "ts")
amount = first_of(raw, "qty", "size", "amount", "volume", "sz")
trades = raw.select(
    pl.col(time).cast(pl.String).alias("time"),
    pl.col(first_of(raw, "price", "px")).cast(pl.Float64).alias("price"),
    pl.col(amount).cast(pl.Float64).abs().alias("size"),
    *[pl.col(c).cast(pl.String).alias(c) for c in ("side", "is_buyer_maker") if c in raw.columns],
)
# Who started the trade: the file's own word, or else whether the price rose.
if "is_buyer_maker" in trades.columns:
    sign = pl.when(pl.col("is_buyer_maker").str.to_lowercase() == "true").then(-1).otherwise(1)
elif "side" in trades.columns and trades["side"][0].lower() in ("buy", "sell"):
    sign = pl.when(pl.col("side").str.to_lowercase() == "buy").then(1).otherwise(-1)
else:
    step = pl.col("price").diff()
    sign = pl.when(step > 0).then(1).when(step < 0).then(-1).forward_fill().fill_null(1)
trades = trades.with_columns(sign.alias("sign"))
if trades["time"][0].isdigit() or trades["time"][0].replace(".", "", 1).isdigit():
    number = trades["time"].cast(pl.Float64)
    scale = 1000 if number.max() < 1e11 else 1 if number.max() < 1e14 else 0.001
    stamp = pl.from_epoch((number * scale).cast(pl.Int64), time_unit="ms")
else:
    stamp = trades["time"].str.to_datetime(time_zone="UTC")
trades = trades.with_columns(stamp.alias("at")).sort("at", maintain_order=True)
print(f"{about['markets'][0]['symbol']} at {about['source']}: {trades.height:,} trades")""",
        ),
        (
            "code",
            """# Roll: a price bouncing between buyers and sellers moves back and forth.
steps = np.diff(trades["price"].to_numpy())
bounce = -float(np.cov(steps[1:], steps[:-1])[0, 1])
if bounce > 0:
    spread = 2 * bounce**0.5
    middle = float(trades["price"].mean())
    print(f"Estimated spread: {spread:.8g}, or {spread / middle * 10_000:.3f} hundredths of a percent")
else:
    print("Price steps do not bounce back on this day, so this estimate does not apply.")""",
        ),
        (
            "code",
            """# Kyle: the price change in each minute against what was bought minus sold.
minutes = (
    trades.group_by_dynamic("at", every="1m")
    .agg(
        flow=(pl.col("sign") * pl.col("size")).sum(),
        first=pl.col("price").first(),
        last=pl.col("price").last(),
    )
    .with_columns(move=pl.col("last") - pl.col("first"))
)
flow, move = minutes["flow"].to_numpy(), minutes["move"].to_numpy()
slope, start = np.polyfit(flow, move, 1)
plt.figure(figsize=(9, 4))
plt.scatter(flow, move, s=8, alpha=0.4)
plt.plot(np.sort(flow), start + slope * np.sort(flow), color="black")
plt.xlabel("Bought minus sold in a minute")
plt.ylabel("Price change in that minute")
plt.show()
print(f"Price moved by {slope:.3g} for each unit bought more than sold.")
print(f"Buying and selling explain {np.corrcoef(flow, move)[0, 1] ** 2:.0%} of the minute moves.")""",
        ),
        (
            "md",
            """## What this means

The spread is what you pay to trade at once. The slope is how far the price
tends to move when buyers outnumber sellers, so a large order costs more than a
small one.

Both are estimates for one day in one market. The slope is what happened
together, not proof that one caused the other.""",
        ),
    ),
)

NOTEBOOKS: dict[str, Notebook] = {
    "random": _RANDOM,
    "spread": _SPREAD,
    "volatility": _VOLATILITY,
    "momentum": _MOMENTUM,
}


def content(kind: str, editor: Editor, store: Path) -> str:
    cells = [
        (form, source.replace("__STORE__", repr(str(store))))
        for form, source in NOTEBOOKS[kind].cells
    ]
    return written(cells, editor)


def written(cells: Sequence[tuple[str, str]], editor: Editor) -> str:
    """A notebook of text ("md") and code cells."""
    if editor == "marimo":
        parts = ["import marimo\n\napp = marimo.App()\n"]
        parts.append("\n@app.cell\ndef _():\n    import marimo as mo\n\n    return (mo,)\n")
        for form, source in cells:
            if form == "md":
                parts.append(
                    f"\n@app.cell\ndef _(mo):\n    mo.md(\n        {source!r}\n    )\n    return\n"
                )
            else:
                body = "".join(f"    {line}\n" if line else "\n" for line in source.splitlines())
                parts.append(f"\n@app.cell\ndef _():\n{body}    return\n")
        return "\n".join(parts) + '\n\nif __name__ == "__main__":\n    app.run()\n'
    return (
        json.dumps(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
                "cells": [
                    {"id": f"study-{n}", "cell_type": "markdown", "metadata": {}, "source": source}
                    if form == "md"
                    else {
                        "id": f"study-{n}",
                        "cell_type": "code",
                        "metadata": {},
                        "source": source,
                        "execution_count": None,
                        "outputs": [],
                    }
                    for n, (form, source) in enumerate(cells)
                ],
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n"
    )


def publish(paths: ProjectPaths, selector: str, base: str, suffix: str, text: str) -> Path:
    """Write a new notebook under a free name; an existing file is never replaced."""
    project = projects.resolve(paths, selector)
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=folder)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        for number in range(1, 100):
            name = f"{base}{'' if number == 1 else f'-{number}'}{suffix}"
            try:
                projects.publish_exclusive(inside, name, text)
            except FileExistsError:
                continue
            return project.directory / "notebooks" / name
    raise FinThesisError("There are too many notebooks with this name.")
