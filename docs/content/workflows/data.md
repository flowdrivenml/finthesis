# Your data

FinThesis keeps data in one place. These four pages of Studio are how you work with it.

## Get data

Download data from the sources Studio lists, such as exchange archives and public APIs. You see the size and the dates before anything is downloaded.

## My data

Every dataset you have, whether you downloaded it or added it yourself. Add a file or a folder of your own, look inside a dataset, check its files and take it off the list. A file you leave where it is stays yours: removing the dataset does not delete it.

The same from a terminal:

```bash
ft data add recording.csv --name mine/btc/trades --type trades --source mine
ft data list
ft data check --full
```

Add `--copy` when the file may change later.

## Instruments

One list of everything that can be traded, with its details.

```bash
ft instruments refresh bybit
ft instruments list --search BTC
```

## Projects

A project keeps its notebooks together. A notebook reads a dataset by name, the same way everywhere.

```python
from forge.datastore import data

trades = data("mine/btc/trades", start="2026-01-01", end="2026-02-01")
```

## Data from the old storage

Older versions kept datasets in a registry, `data/database/finthesis.sqlite3`. FinThesis no longer reads datasets from it and never changes or deletes it. To use a file from that time, add it in My data. Past research results stay readable with `ft research results`.

The old commands for acquiring, normalizing, merging and converting data are gone. The Rust Engine and the code that makes the Standard format are still in the repository for the next version.
