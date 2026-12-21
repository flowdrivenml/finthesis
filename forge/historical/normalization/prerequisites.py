"""Resolve historical prerequisites only for committed processing operations."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any

from forge.historical.archives.config import AcquisitionConfig, AcquisitionInterval, ArchiveRequest
from forge.historical.archives.selection import ArchiveSelection
from forge.historical.metadata.scope import EnrichmentScope, archives
from forge.historical.metadata.scope import request as archive_request
from forge.historical.metadata.service import enrich_registry
from forge.historical.normalization.config import (
    NormalizationRecipe,
    NormalizationSource,
    PreparationRequest,
)
from forge.markets.readiness import ensure_catalogue
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.http.configured import offline
from forge.shared.paths import ProjectPaths
from forge.storage.models import StorageFilters
from forge.storage.registry import parameters, scan


def archive_filters(
    request: ArchiveRequest | NormalizationSource, interval: AcquisitionInterval
) -> StorageFilters:
    source_key = request.source_key if isinstance(request, NormalizationSource) else None
    return StorageFilters(
        exchange=request.exchange,
        market=request.market_category,
        instrument_type=request.instrument_type,
        instrument=request.scope.identifier,
        scope_kind=request.scope.kind,
        data_type=request.data_type,
        status="complete",
        origin="external" if source_key else None,
        raw_source_key=source_key,
        feed=(request.source_options.feed if request.source_options else "incremental")
        if request.exchange == "gateio" and request.data_type == "order_book_l2"
        else None,
        start=interval.start,
        end=interval.end,
    )


async def matching_archives(
    c: AsyncConnection[TupleRow], paths: ProjectPaths, filters: StorageFilters
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    after = 0
    while page := await scan(c, parameters(paths.raw_dir, filters, include_unusable=True), after):
        rows.extend(page)
        after = max(int(str(row["id"])) for row in page)
    return rows


async def catalogue_for_acquisition(
    paths: ProjectPaths, settings: HttpSettings, config: AcquisitionConfig
) -> dict[str, object]:
    """Collect just the missing provider scopes before archive discovery."""
    result = await ensure_catalogue(
        database_dsn(paths.root),
        settings,
        scopes=sorted(
            {
                (r.exchange, r.instrument_type, r.market_category, r.scope.kind, r.scope.identifier)
                for r in config.requests
            }
        ),
        start=config.interval.start,
        end=config.interval.end,
        allow_network=not offline(),
    )

    if result["status"] == "cancelled":
        raise asyncio.CancelledError
    return result


async def _selection(
    c: AsyncConnection[TupleRow],
    paths: ProjectPaths,
    recipe: AcquisitionConfig | NormalizationRecipe | PreparationRequest | tuple[int, ...],
    pinned: ArchiveSelection | None,
) -> tuple[int, ...]:
    if pinned is not None:
        return tuple(a.local_archive_id for a in pinned.archives)
    if isinstance(recipe, tuple):
        return recipe
    if isinstance(recipe, PreparationRequest):
        return tuple(i.archive_id for i in recipe.inputs)
    ids: set[int] = set()
    for request in recipe.requests:
        filters = archive_filters(request, recipe.interval)
        if filters.origin != "external":
            rows = await matching_archives(c, paths, filters)
            ids.update(int(str(row["id"])) for row in rows if row.get("remote_archive_id"))
    return tuple(sorted(ids))


async def prerequisites(
    paths: ProjectPaths,
    settings: HttpSettings,
    recipe: AcquisitionConfig | NormalizationRecipe | PreparationRequest | tuple[int, ...],
    *,
    pinned: ArchiveSelection | None = None,
    catalogue: dict[str, object] | None = None,
    profile_root: Path | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Resolve only managed remote copies. Explicit registrations keep their immutable bindings.

    Close the selection transaction before any provider I/O. The subsequent
    read-only batch plan rechecks all selection pins and interval coverage.
    """
    dsn = database_dsn(paths.root)
    async with database_connection(dsn) as c, c.transaction(readonly=True):
        ids = await _selection(c, paths, recipe, pinned)
        if not ids:
            return {}
        rows = await archives(c, paths, EnrichmentScope(archive_ids=ids))
    if not rows:
        return {}
    if catalogue is None:
        starts = [datetime.fromisoformat(str(r["start_at"])) for r in rows if r["start_at"]]
        ends = [datetime.fromisoformat(str(r["end_at"])) for r in rows if r["end_at"]]
        catalogue = await ensure_catalogue(
            dsn,
            settings,
            scopes=sorted({archive_request(row) for row in rows}),
            start=min(starts, default=None),
            end=max(ends, default=None),
            allow_network=not offline(),
        )
        if catalogue["status"] == "cancelled":
            raise asyncio.CancelledError
    evidence = await enrich_registry(
        dsn,
        paths,
        archive_ids=tuple(row["id"] for row in rows),
        profile_root=profile_root,
        executable=executable,
    )
    return {"catalogue": catalogue, "historical_metadata": evidence}
