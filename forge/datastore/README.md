# The new data registry

    source -> raw files -> adapter -> canonical Parquet -> anyone reads it

A dataset is a folder with a `dataset.json`, under `data/store/<raw|canonical>/<name>/`
(`data/store-testing/` for testing). The files are the truth: `datastore.sqlite3`
beside the current registry only indexes them and `ft data rebuild` makes it again.
The current registry is only ever read, by `ft data old`.

    ft data add FILE_OR_FOLDER --name NAME --type TYPE --source SOURCE [--copy]
    ft data list | show NAME | check [NAME] [--full] | remove NAME | rebuild | old

```python
from forge.datastore import data

trades = data("binance/btcusdt-perp/trades", start="2026-01-01", end="2026-02-01")
```

`formats.toml` is the only definition of the canonical columns. A file left where it
is and then edited in place cannot keep its old version: use `--copy` if it may change.

## Get data through finthesis-adapters

The Binance page's **Bars** uses the separate `finthesis-adapters` program,
expected beside this checkout (or named by `FINTHESIS_ADAPTERS`):

```sh
cargo build --release --manifest-path ../finthesis-adapters/Cargo.toml
```

Studio reviews the size and dates first, downloads into `data/adapters`, checks
the result and adds both the raw and canonical datasets, which point at those
files. Trades still use the historical downloader.

Bybit's bars, mark and index prices, funding, open interest, long/short ratio
and option volatility come the same way, from its public API. Its bars open at
the previous close, so they are not the same as bars made from trades.

## Alpaca

Bars for US stocks and ETFs come from Alpaca with the person's own key, for
their own research only. The answers are kept as sent, and the same bars in the
`bars` format beside them, with `shares` as the volume unit. The data must not
be shared or published.
