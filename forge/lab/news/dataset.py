"""A saved selection of news, with fixed columns, for notebooks.

`published_at` is when the source says it was published. `first_seen_at` is when
Studio first saw it, which is the earliest time you could have acted on it here.
"""

import json
import os
import re
import shutil
import tempfile
from datetime import UTC, date, datetime
from importlib import import_module
from pathlib import Path
from typing import Any, cast

from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from .models import Item

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")


def folder(data_root: Path | None = None) -> Path:
    if data_root is None:
        managed = os.environ.get("FINTHESIS_RESEARCH_DATA_ROOT")
        data_root = Path(managed) if managed else ProjectPaths.resolve().data_root
    return data_root / "news" / "datasets"


def _time(value: str) -> datetime | None:
    # A day without an hour has no moment.
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if len(value) > 10 else None


def save(
    root: Path,
    name: str,
    items: list[Item],
    *,
    filters: dict[str, str],
    gaps: list[tuple[str, float, float]],
) -> dict[str, Any]:
    """Write a new dataset; an existing one is never replaced."""
    pa: Any = import_module("pyarrow")
    pq: Any = import_module("pyarrow.parquet")

    if not NAME.fullmatch(name):
        raise FinThesisError("Use letters, numbers, _ or - for the name.")
    if not items:
        raise FinThesisError("There is nothing to save with these filters.")
    destination = root / name
    if destination.exists():
        raise FinThesisError("A news dataset with this name already exists.")
    moment = pa.timestamp("us", tz="UTC")
    table = pa.table(
        {
            "published_at": pa.array([_time(i.published_at) for i in items], moment),
            "published_date": pa.array(
                [date.fromisoformat(i.published_at[:10]) for i in items], pa.date32()
            ),
            "first_seen_at": pa.array([_time(i.first_seen_at) for i in items], moment),
            "source": [i.source for i in items],
            "source_id": [i.source_id for i in items],
            "type": [i.type for i in items],
            "title": [i.title for i in items],
            "url": [i.url for i in items],
            "markets": pa.array([i.markets for i in items], pa.list_(pa.string())),
            "source_type": [i.source_type for i in items],
            "backfilled": [i.backfilled for i in items],
            "new_title": [i.new_title for i in items],
        }
    )
    start = min(i.published_at for i in items)
    end = max(i.published_at for i in items)
    used = {i.source for i in items}
    manifest: dict[str, Any] = {
        "kind": "finthesis_news",
        "version": 1,
        "name": name,
        "saved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "filters": filters,
        "period": {"start": start, "end": end},
        "rows": len(items),
        "backfilled_rows": sum(i.backfilled for i in items),
        # Times Studio was not checking; news may be missing or seen late.
        "gaps": [
            {"source": source, "from": _stamp(a), "to": _stamp(b)}
            for source, a, b in gaps
            if source in used and _stamp(b) >= start and _stamp(a) <= end + "~"
        ],
    }
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    working = Path(tempfile.mkdtemp(prefix=".saving-", dir=root))
    try:
        pq.write_table(table, working / "items.parquet")
        (working / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        working.rename(destination)
    except OSError:
        shutil.rmtree(working, ignore_errors=True)
        raise FinThesisError("The news dataset could not be written.") from None
    return manifest


def _stamp(value: float) -> str:
    return datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def manifests(root: Path) -> list[dict[str, Any]]:
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in sorted(root.glob("[!.]*/manifest.json")):
        try:
            found.append(cast("dict[str, Any]", json.loads(path.read_text())))
        except (OSError, ValueError):
            continue
    return found


def _existing(name: str, data_root: Path | None) -> Path:
    path = folder(data_root) / name
    if not NAME.fullmatch(name) or not (path / "items.parquet").is_file():
        raise FinThesisError(f"There is no news dataset called {name!r}.")
    return path


def load_news(name: str, *, data_root: Path | None = None) -> Any:
    """The saved rows as a Polars DataFrame."""
    import polars as pl

    return pl.read_parquet(_existing(name, data_root) / "items.parquet")


def news_info(name: str, *, data_root: Path | None = None) -> dict[str, Any]:
    """Filters, period, row count and the times Studio was not checking."""
    return cast(
        "dict[str, Any]", json.loads((_existing(name, data_root) / "manifest.json").read_text())
    )
