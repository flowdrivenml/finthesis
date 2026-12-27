"""One list of everything that can be traded, and its details.

    from forge.instruments import instruments
    table = instruments(exchange="bybit", type="perpetual")

Reading never contacts an exchange. `ft instruments refresh` does.
"""

from pathlib import Path

import polars as pl

from forge.instruments import query
from forge.startup.context import build_context

__all__ = ["instruments"]


def instruments(
    exchange: str | None = None,
    type: str | None = None,
    *,
    section: str | None = None,
    search: str = "",
    history: bool = False,
    data_root: Path | None = None,
) -> pl.DataFrame:
    """Current instruments as a Polars table, or every saved row with history=True."""
    root = data_root or build_context().paths.data_root
    found = query.table(root, exchange, history=history)
    return query.filtered(found, search=search, type=type, section=section)
