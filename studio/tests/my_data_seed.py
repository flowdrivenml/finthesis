"""Invented datasets for the My data browser test, in its temporary home.

Large files are only names with a size: they hold nothing and take no space.
"""

import hashlib
import json
import os
import sys
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from forge.datastore import reads
from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import Research, projects
from forge.lab.tracking import Metric, prepare, publish
from forge.shared.paths import ProjectPaths
from forge.startup.context import build_context

DAY = 86_400 * 10**9
ROWS = "1,87421.10,0.004,349.68,{0}012,true\n2,87421.00,0.120,10490.52,{0}157,false\n"


def days(first: str, last: str, *without: str) -> list[date]:
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    every = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return [day for day in every if str(day) not in without]


def moment(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def market(source: str, base: str, category: str = "linear") -> dict[str, str]:
    if category == "stock":
        return {
            "id": f"{source}:stock:{base}",
            "symbol": base,
            "instrument": "stock",
            "base": base,
            "quote": "USD",
        }
    return {
        "id": f"{source}:{category}:{base}USDT",
        "symbol": f"{base}USDT",
        "instrument": "perpetual",
        "base": base,
        "quote": "USDT",
        "settle": "USDT",
    }


def put(
    store: Store,
    name: str,
    type: str,
    on: list[date],
    each: int,
    *,
    kind: str = "raw",
    source: str = "",
    markets: list[dict[str, str]] | None = None,
    folder: Path | None = None,
    real: bool = False,
    **more: object,
) -> None:
    source = source or name.split("/")[0]
    where = folder or store.paths.data_root / "downloads-testing" / kind / name
    where.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, object]] = []
    for day in on:
        path = where / f"{type}-{day}{'.parquet' if kind == 'canonical' else '.zip'}"
        if real:
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(f"{day}.csv", ROWS.format(moment(day)))
        else:
            with path.open("wb") as out:
                out.write(name.encode() + str(day).encode())
                out.truncate(each)
        found = path.stat()
        content = path.read_bytes() if real else (name + kind + str(day)).encode()
        file: dict[str, object] = {
            "path": str(path),
            "fingerprint": "sha256:" + hashlib.sha256(content).hexdigest(),
            "bytes": found.st_size,
            "mtime_ns": found.st_mtime_ns,
            "start_time": moment(day) * 10**9,
            "end_time": moment(day) * 10**9 + DAY - 1,
        }
        if source != "my-files":
            file |= {"key": path.name, "url": f"https://example.com/{path.name}"}
        files.append(file)
    version: dict[str, object] = {
        "version": 1,
        "created_at": "2026-12-24T10:00:00+00:00",
        "files": files,
    }
    if kind == "canonical":
        version |= {"adapter": "seed 1", "made_from": [{"name": name, "version": 1}]}
    manifest = store.folder(kind, name)
    manifest.mkdir(parents=True, exist_ok=True)
    (manifest / "dataset.json").write_text(
        json.dumps(
            {
                "kind": kind,
                "name": name,
                "type": type,
                "format": "zip",
                "source": source,
                "terms": "The original files, unchanged. The source's terms apply.",
                "markets": markets or [],
                "versions": [version],
            }
            | more
        )
    )


def seed(store: Store, own: Path) -> None:
    btc, eth = market("binance", "BTC"), market("bybit", "ETH")
    apple = market("alpaca", "AAPL", "stock")
    trades = "binance/linear/btcusdt/trades"
    held = days("2026-01-01", "2026-06-30", "2026-03-14", "2026-03-15")
    put(store, trades, "trades", held, 119_000_000, markets=[btc])
    small = "binance/linear/btcusdt/funding"
    year = days("2026-01-01", "2026-12-24")
    put(store, small, "funding", year, 900, markets=[btc])
    put(store, small, "funding", year, 700, kind="canonical", markets=[btc])
    march = days("2026-03-01", "2026-03-31")
    book = "binance/linear/btcusdt/order-book"
    put(store, book, "order-book", march, 316_000_000, markets=[btc])
    name = "bybit/linear/ethusdt/trades"
    spring = days("2026-04-01", "2026-06-30")
    put(store, name, "trades", spring, 60_000_000, markets=[eth])
    april = days("2026-04-01", "2026-04-30")
    put(store, name, "trades", april, 20_000_000, kind="canonical", markets=[eth])
    name = "bybit/linear/ethusdt/bars-1m"
    put(store, name, "bars-1m", year, 60_000, markets=[eth])
    put(store, name, "bars-1m", year, 45_000, kind="canonical", markets=[eth])
    put(
        store,
        "bybit/linear/ethusdt/mark-1m",
        "mark-1m",
        days("2026-11-01", "2026-11-05", "2026-11-03"),
        0,
        markets=[eth],
        real=True,
        nothing=[{"first": "2026-11-03", "last": "2026-11-03", "asked": "2026-12-20"}],
    )
    open_days = [d for d in days("2026-01-02", "2026-12-24") if d.weekday() < 5]
    name = "alpaca/stock/aapl/bars-1d"
    terms = "Alpaca market data. For your own research only."
    put(store, name, "bars-1d", open_days, 700, markets=[apple], terms=terms)
    put(
        store,
        name,
        "bars-1d",
        open_days,
        500,
        kind="canonical",
        markets=[apple],
        terms=terms,
    )
    put(
        store,
        "my-files/my-recording",
        "order-book",
        days("2026-05-02", "2026-05-31"),
        40_000_000,
        source="my-files",
        folder=own / "recording",
        title="My recording",
    )
    store.rebuild()


def result(paths: ProjectPaths, store: Store, project: str) -> None:
    """A saved result from before the last 30 days were downloaded."""
    trades = store.load("bybit/linear/ethusdt/trades", "raw")
    asked = reads.Read(kind="raw", name=trades.name)
    reads.noted(trades, asked, reads.current(trades, asked)[:-30])
    research = Research.open(project, root=paths.root, notebook="first.ipynb")
    metrics = {"sharpe": Metric(value=1.4, meaning="Sharpe ratio", unit="ratio")}
    publish(research, prepare(research, uuid4(), metrics=metrics))


def main() -> None:
    if not Path.home().name.startswith("finthesis-studio-"):
        raise RuntimeError("Only for a temporary test home.")
    context = build_context(
        project_root=Path(os.environ["FINTHESIS_PROJECT_ROOT"]), testing=True
    )
    store = Store(context.paths, testing=True)
    seed(store, Path.home() / "own files")
    for number in range(int(sys.argv[1]) if len(sys.argv) > 1 else 0):
        put(
            store,
            f"kraken/spot/coin-{number:04}/trades",
            "trades",
            days("2026-01-01", "2026-01-05", "2026-01-03"),
            1000,
            markets=[
                {"id": f"k{number}", "symbol": f"C{number:04}", "instrument": "spot"}
            ],
        )
    store.rebuild()
    for project, names in {
        "funding_study": [
            "binance/linear/btcusdt/trades",
            "binance/linear/btcusdt/funding",
        ],
        "night_momentum": [
            "binance/linear/btcusdt/trades",
            "bybit/linear/ethusdt/trades",
            "my-files/my-recording",
        ],
    }.items():
        made = projects.initialize(context.paths, project)
        projects.notebook(context.paths, made.id, "first")
        for name in names:
            use.record(store, made, name)
        if project == "night_momentum":
            result(context.paths, store, made.id)
        print(made.id)


if __name__ == "__main__":
    main()
