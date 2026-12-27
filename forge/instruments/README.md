# Instruments

One list of everything that can be traded, and its details. It does not know what
you downloaded, and nothing else has to be installed or running.

    ft instruments refresh [bybit ...]
    ft instruments list --search BTC --exchange bybit --type perpetual
    ft instruments show bybit linear BTCUSDT

```python
from forge.instruments import instruments
table = instruments(exchange="bybit", type="perpetual")   # current rows
table = instruments(exchange="bybit", history=True)       # all rows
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
