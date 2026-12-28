"""What notebooks use: ``data("source/market/type")``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, overload

from forge.shared.paths import ProjectPaths

from .store import Store, StoreError


def nanoseconds(value: str | int | datetime) -> int:
    """UTC nanoseconds from a date, an ISO text or a number of nanoseconds."""
    if isinstance(value, int):
        return value
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment
    since = moment - datetime(1970, 1, 1, tzinfo=UTC)
    return (since.days * 86_400 + since.seconds) * 10**9 + since.microseconds * 1_000


@overload
def data(
    name: str,
    *,
    version: int | None = None,
    start: str | int | datetime | None = None,
    end: str | int | datetime | None = None,
    kind: Literal["canonical"] = "canonical",
    paths: ProjectPaths | None = None,
) -> Any: ...
@overload
def data(
    name: str,
    *,
    version: int | None = None,
    start: None = None,
    end: None = None,
    kind: Literal["raw"],
    paths: ProjectPaths | None = None,
) -> list[Path]: ...


def data(
    name: str,
    *,
    version: int | None = None,
    start: str | int | datetime | None = None,
    end: str | int | datetime | None = None,
    kind: Literal["canonical", "raw"] = "canonical",
    paths: ProjectPaths | None = None,
) -> Any:
    """Canonical data as a Polars LazyFrame, ``start`` included and ``end`` not.

    ``kind="raw"`` returns the paths of the files exactly as the source gave them.
    """
    store = Store(paths or ProjectPaths.resolve())
    dataset = store.load(name, kind)
    chosen = dataset.version(version)
    if (state := store.state(dataset, chosen)) != "ready":
        if state == "missing" and store.deleted(dataset, chosen):
            raise StoreError(
                f"Some files of version {chosen.version} of {name} were deleted. "
                "Use the newest version, or download those days again."
            )
        raise StoreError(
            f"A file of {name} is {state}. Run `ft data check {name} --full` to look closer."
        )
    files = [store.location(dataset, file) for file in chosen.files]
    if kind == "raw":
        if start is not None or end is not None:
            raise StoreError("Raw files cannot be cut by time.")
        return files

    import polars as pl

    low = None if start is None else nanoseconds(start)
    high = None if end is None else nanoseconds(end)
    ordered = sorted(
        zip(chosen.files, files, strict=True), key=lambda item: item[0].start_time or 0
    )
    frame = pl.concat([pl.scan_parquet(path) for _, path in ordered])
    time = pl.col("event_time").cast(pl.Int64)
    if low is not None:
        frame = frame.filter(time >= low)
    if high is not None:
        frame = frame.filter(time < high)
    return frame
