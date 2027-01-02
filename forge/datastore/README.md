# The data registry

    source -> raw files -> adapter -> canonical Parquet -> anyone reads it

A dataset is a folder with a `dataset.json`, under `data/store/<raw|canonical>/<name>/`
(`data/store-testing/` for testing). The files are the truth: `datastore.sqlite3`
only indexes them and `ft data rebuild` makes it again.
The registry of the removed storage is never written.

    ft data add FILE_OR_FOLDER --name NAME --type TYPE --source SOURCE [--copy]
    ft data list | show NAME | check [NAME] [--full] | remove NAME | rebuild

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
files.

Binance's trades, and Bybit's trades and order books, come from Get data, which keeps the
originals in `data/downloads`.
The same program makes their Standard format when you choose **Original and Standard
format**, or later with **Make Standard format** in My data. `finthesis-adapters list`
says what it can convert, and `forge/getdata/standard.py` asks it one file at a time.
A result is added only when it is whole, with the fingerprint of its original. If the
source corrects a file, a new result is made beside the old one.

Bybit's bars, mark and index prices, funding, open interest, long/short ratio
and option volatility come the same way, from its public API. Its bars open at
the previous close, so they are not the same as bars made from trades.

## Alpaca

Bars for US stocks and ETFs come from Alpaca with the person's own key, for
their own research only. The answers are kept as sent, and the same bars in the
`bars` format beside them, with `shares` as the volume unit. The data must not
be shared or published.

## Deleting

`Store.cut` deletes datasets, or some files of their newest version, which makes a new version. It deletes only files that FinThesis downloaded or made, inside `data/downloads` and `data/adapters`. A file that another dataset or an older version uses stays. A note in `data/store/.deleting` comes first, then `dataset.json`, the database, and the files last. `Store.leftovers` finds what a stopped deletion left.

## What a notebook read

`data(...)` and the readers in Get data's notebooks note the files they read, by fingerprint and days, in `.reads/` inside the project. No data is copied. `forge.lab.tracking.prepare` puts the same list in a saved result. `reads.py` compares it with what is there now, and finds the same files again by fingerprint. Files opened directly by their path are not noted.
