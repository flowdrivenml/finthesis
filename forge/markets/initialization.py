"""Full, explicit market initialization under caller-owned workspace access."""

from collections.abc import Callable

from forge.historical.metadata.service import enrich_registry
from forge.markets.progress import ProgressCallback
from forge.markets.ranking.coordination import ranking_lock
from forge.markets.ranking.workflow import STANDARD_POLICIES, reason, refresh_and_publish
from forge.markets.service import collect
from forge.shared.config.models import HttpSettings
from forge.shared.database.connection import database_connection
from forge.shared.paths import ProjectPaths


async def initialize(
    dsn: str,
    paths: ProjectPaths,
    settings: HttpSettings,
    *,
    progress: ProgressCallback | None = None,
    stage: Callable[[str], None] | None = None,
) -> dict[str, object]:
    """Collect all scopes, enrich historical identities and publish both presets."""
    if stage is not None:
        stage("Market catalogue")
    sync = await collect(dsn, settings, metadata=True, progress=progress)
    stages = [{"stage": "catalogue", **sync}]
    if sync.get("status") == "cancelled":
        return {
            "schema_version": 1,
            "status": "cancelled",
            "stages": stages,
            "rankings": [
                {"policy": name, "status": "failed", "error": "Metadata collection cancelled."}
                for name in STANDARD_POLICIES
            ],
        }
    if stage is not None:
        stage("Historical metadata")
    try:
        enrichment = await enrich_registry(dsn, paths)
    except Exception as error:
        enrichment = {"status": "failed", "error": reason(error)}
    stages.append({"stage": "historical_metadata", **enrichment})
    if stage is not None:
        stage("Market observations")
    async with database_connection(dsn) as owner, ranking_lock(owner):
        result = await refresh_and_publish(
            dsn, settings, paths.config_dir / "markets/rankings", progress=progress, stage=stage
        )
    if result.get("status") != "cancelled" and (
        sync.get("status") != "complete" or enrichment.get("status") != "complete"
    ):
        result["status"] = "partial"
    return {**result, "stages": stages}
