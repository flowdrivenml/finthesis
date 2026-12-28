"""Reading the saved list. Nothing here contacts an exchange."""

from pathlib import Path

import polars as pl

from forge.instruments import store
from forge.instruments.model import SCHEMA


def table(data_root: Path, exchange: str | None = None, *, history: bool = False) -> pl.DataFrame:
    """The current rows, or every row, of one exchange or all that are on show."""
    frames = [
        store.load(path)
        for name in ([exchange] if exchange else store.shown(data_root))
        if (path := store.path_of(data_root, name)).exists()
    ]
    if not frames:
        return pl.DataFrame(schema=SCHEMA)
    found = pl.concat(frames)
    return found if history else found.filter(pl.col("valid_to").is_null())


def filtered(
    found: pl.DataFrame,
    *,
    search: str = "",
    type: str | None = None,
    section: str | None = None,
) -> pl.DataFrame:
    if type:
        found = found.filter(pl.col("type") == type)
    if section:
        found = found.filter(pl.col("section") == section)
    for word in search.lower().split():
        found = found.filter(
            pl.any_horizontal(
                pl.col(name).str.to_lowercase().str.contains(word, literal=True).fill_null(False)
                for name in ("symbol", "base", "coin", "quote", "exchange")
            )
        )
    return found
