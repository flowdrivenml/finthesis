"""An invented stock list, so the browser test never needs a real one."""

import os
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from forge.instruments import finance_database, store
from forge.tests.unit.instruments.list_samples import SEVEN, parquet

root = Path(os.environ["FINTHESIS_PROJECT_ROOT"]) / "data"
now = datetime.now(UTC)
table = finance_database.convert("stocks", parquet(SEVEN))
empty = pl.DataFrame(schema=store.SCHEMA)
merged, _ = finance_database.merge(empty, table, int(now.timestamp() * 1e9))
path = finance_database.path_of(root, "stocks")
store.write_table(path, merged, {"updated": now.isoformat()})
