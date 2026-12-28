# Instruments

One list of everything that can be traded, and its details. It does not know what
you downloaded, and nothing else has to be installed or running.

    ft instruments refresh [bybit ...]
    ft instruments list --search BTC --exchange bybit --type perpetual
    ft instruments show bybit linear BTCUSDT

```python
from forge.instruments import instruments

table = instruments(exchange="bybit", type="perpetual")  # current rows
table = instruments(exchange="bybit", history=True)  # all rows
```

Reading never contacts an exchange. Only public addresses are used.

## Storage

`data/instruments/<exchange>.parquet`, every file with the same columns
(`model.py`). An instrument is `exchange` + `section` + `symbol`.

- `everything` is the exchange's own record as JSON, numbers as they arrived, without live values.
- A changed detail closes the row (`valid_to`) and adds one. Nothing is deleted.
- A section keeps its old list when any page fails, the answer is empty, or more
  than 20% and more than 20 of its unexpired instruments are suddenly missing.

Each exchange is one file in `exchanges/`: its requests and its field names.

## More exchanges through CCXT

CCXT stays optional. It runs from the environment chosen on the CCXT page, one
process per exchange, and only `fetch_markets()` is called (`ccxt_worker.py`).
These files are in `data/instruments/ccxt/`, with `source` `ccxt <version>`.

    ft instruments refresh kraken

- `symbol` is CCXT's `id`, the exchange's own name for it.
- Fees and maximum leverage are filled only when the exchange's record states them.
- Precision in significant digits is not a step, so both steps stay empty.
- Only a common detail makes history; otherwise the newest record replaces the old one.
  BingX works out its smallest order from the price, so that one makes no history either.
- An instrument is delisted when missing from two good refreshes an hour apart.

## What's new

`whats_new.py` reads only the saved history. The first refresh of each part of an
exchange is the starting point. Options of one coin with one expiry share a line.
