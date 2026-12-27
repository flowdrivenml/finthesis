"""The current registry's datasets, listed as ``old``. Read only."""

from __future__ import annotations

import sqlite3
from typing import Any, NamedTuple

from forge.datasets import workspace_inventory
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

STAGES = ("Merged", "Converted", "Normalized", "Raw")


class Old(NamedTuple):
    stage: str
    name: str
    exchange: str | None
    data_type: str | None
    start: str | None
    finish: str | None
    bytes: str | None
    state: str


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def old_row(stage: str, row: dict[str, Any]) -> Old:
    exchange = row.get("exchange") or ",".join(row.get("exchanges") or []) or None
    kind = row.get("data_type") or ",".join(row.get("kinds") or []) or None
    parts = (exchange, row.get("symbol") or row.get("publication"), kind)
    return Old(
        stage,
        "/".join(str(part) for part in parts if part).lower() or stage.lower(),
        exchange,
        kind,
        _text(row.get("start")),
        _text(row.get("finish")),
        _text(row.get("recorded_bytes")),
        str(row["state"]),
    )


async def old_datasets(paths: ProjectPaths) -> list[Old]:
    found: list[Old] = []
    try:
        for stage in STAGES:
            offset, more = 0, True
            while more:
                rows, more = await workspace_inventory.stage_page(paths, stage, offset)
                found += [old_row(stage, row) for row in rows]
                offset += len(rows)
    except (FinThesisError, sqlite3.Error, OSError) as error:
        raise FinThesisError("The current registry cannot be read.") from error
    return found
