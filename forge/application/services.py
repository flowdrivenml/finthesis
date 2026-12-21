"""Explicit resource and maintenance requests for the Forge application."""

from typing import Any
from uuid import UUID

from pydantic import TypeAdapter

from forge.application.actions import BY_KEY, Values
from forge.application.workflows import Progress, value, workflow
from forge.features import workloads
from forge.historical.archives.storage.files import disk
from forge.historical.drafts import write_new
from forge.historical.engine import managed
from forge.historical.engine.process import ProcessControl, controlled_thread
from forge.historical.engine.runtime import runtime_report
from forge.markets.initialization import initialize
from forge.markets.models import Exchange, Market
from forge.markets.ranking import deletion, policy
from forge.markets.ranking import service as ranking
from forge.markets.ranking.coordination import ranking_lock
from forge.markets.ranking.workflow import refresh_and_publish
from forge.markets.readiness import ensure_metadata
from forge.markets.repository import browse as market_browse
from forge.markets.service import collect
from forge.shared.config.library import resolve_config_file
from forge.shared.database.connection import database_connection, database_dsn, database_environment
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def words(v: Values, key: str) -> list[str]:
    return [entry.strip() for entry in value(v, key).split(",") if entry.strip()]


def optional(v: Values, key: str) -> str | None:
    return value(v, key) or None


async def markets(
    action: str, v: Values, context: ApplicationContext, progress: Progress
) -> object:
    dsn = database_dsn(context.paths.root)
    exchanges, categories = words(v, "exchanges"), words(v, "markets")
    instrument = optional(v, "instrument")
    if action == "ensure":
        return await ensure_metadata(
            dsn,
            context.settings.http,
            paths=context.paths,
            stage=progress,
            exchanges=TypeAdapter(list[Exchange]).validate_python(exchanges) or None,
            markets=TypeAdapter(list[Market]).validate_python(categories) or None,
            progress=progress,
        )
    if action in {"sync", "refresh"}:
        return await collect(
            dsn,
            context.settings.http,
            metadata=action == "sync",
            exchanges=TypeAdapter(list[Exchange]).validate_python(exchanges) or None,
            markets=TypeAdapter(list[Market]).validate_python(categories) or None,
            symbol=instrument,
            progress=progress,
        )
    limit = int(v.get("limit", 50))
    async with database_connection(dsn) as connection:
        rows = await market_browse(
            connection,
            exchanges=exchanges or None,
            markets=categories or None,
            symbol=instrument,
            limit=2 if action == "show" else limit + 1,
            offset=int(v.get("offset", 0)),
            sort=optional(v, "sort") or "identity",
            descending=bool(v["descending"]) if "descending" in v else None,
            reference=optional(v, "reference"),
            base_asset=optional(v, "base_asset"),
            quote_asset=optional(v, "quote_asset"),
            match=optional(v, "match"),
            search=optional(v, "search"),
            instrument_type=optional(v, "instrument_type"),
            settlement_asset=optional(v, "settlement_asset"),
            status=optional(v, "status"),
            availability=optional(v, "availability"),
        )
    if action == "show" and not rows:
        raise FinThesisError("Instrument reference was not found.")
    return {
        "instruments": rows[:limit],
        "has_more": len(rows) > limit,
        "semantics": "Stored observations. Missing values are unknown; turnover retains native units.",
    }


async def ranks(
    action: str,
    v: Values,
    context: ApplicationContext,
    progress: Progress,
    reviewed: tuple[frozenset[str], frozenset[str]] | None = None,
) -> object:
    paths = context.paths
    directory = paths.config_dir / "markets/rankings"
    reference = optional(v, "reference")
    if action in {"new", "validate", "build"}:
        path = resolve_config_file(directory, value(v, "reference"))
        if action == "new":
            return {"status": "created", "path": str(await disk(write_new, path, policy.TEMPLATE))}
        config = await disk(policy.load_policy, path)
        if action == "validate":
            return {"valid": True, "policy": policy.policy_document(config)}
        async with (
            database_connection(database_dsn(paths.root)) as connection,
            ranking_lock(connection),
        ):
            return {
                "status": "published",
                "snapshot_id": str(await ranking.build(connection, path.stem, config)),
            }
    dsn = database_dsn(paths.root)
    async with database_connection(dsn) as connection:
        if action == "delete":
            return await deletion.delete_snapshots(
                connection,
                paths,
                reference,
                all_snapshots=bool(v.get("all")),
                apply=reviewed is not None,
                expected=reviewed[0] if reviewed else None,
                expected_eligible=reviewed[1] if reviewed else None,
            )
        if action == "update":
            async with ranking_lock(connection):
                return await refresh_and_publish(
                    dsn,
                    context.settings.http,
                    directory,
                    (reference,) if reference else ("turnover", "volume"),
                    progress=progress,
                )
        async with ranking_lock(connection, shared=True):
            limit = int(v.get("limit", 50))
            if action == "list":
                rows = await ranking.list_snapshots(
                    connection,
                    limit + 1,
                    offset=int(v.get("offset", 0)),
                    search=value(v, "search"),
                    currency=optional(v, "currency"),
                    universe=optional(v, "universe"),
                    sort=value(v, "sort"),
                    descending=bool(v.get("descending", True)),
                )
                return {"rankings": rows[:limit], "has_more": len(rows) > limit}
            try:
                identity = UUID(str(reference))
            except ValueError:
                identity = await ranking.latest_snapshot(
                    connection, resolve_config_file(directory, str(reference)).stem
                )
            result = await ranking.show(
                connection,
                identity,
                instrument_type=optional(v, "instrument_type"),
                base_asset=optional(v, "base_asset"),
                quote_asset=optional(v, "quote_asset"),
                match=optional(v, "match"),
            )
            from forge.markets.models import array, obj

            entries = [obj(entry) for entry in array(result["entries"])]
            if conversion := optional(v, "conversion"):
                selected = [
                    entry
                    for entry in entries
                    if conversion in {str(entry["position"]), entry["instrument_reference"]}
                ]
                if not selected:
                    raise FinThesisError("No matching entry in the pinned snapshot.")
                result["selected_conversion"] = selected[0]
            shown = (
                entries
                if v.get("excluded")
                else [entry for entry in entries if entry["position"] is not None]
            )
            result["entries"] = shown if v.get("all") else shown[:limit]
            result["entries_truncated"] = not v.get("all") and len(shown) > limit
            return result


async def system(key: str, v: Values, context: ApplicationContext, progress: Progress) -> object:
    paths = context.paths
    reference = value(v, "reference")
    if key == "init":
        # Studio has already opened and verified this registry. Database
        # migrations stay separate from the requested provider operation.
        return await initialize(
            database_dsn(paths.root),
            paths,
            context.settings.http,
            progress=progress,
            stage=progress,
        )
    if key == "research replay":
        target = value(v, "target")
        request = await disk(workloads.read, target, paths.root / reference)
        progress(f"Running local {target} workload")
        return await workloads.run(paths, target, request)
    if key == "engine status":
        return await disk(managed.inventory, paths, research=True)
    if key == "engine runtime":
        return await disk(runtime_report, paths, reference)
    if key == "engine build":
        builds: list[dict[str, Any]] = []
        building = not v.get("dry_run")
        offline = bool(v.get("offline"))
        jobs = int(v["jobs"]) if v.get("jobs") else None

        async def target_result(target: managed.Target) -> dict[str, Any]:
            if not building:
                return await disk(managed.plan, paths, target, offline=offline, jobs=jobs)

            def build_engine(control: ProcessControl) -> dict[str, Any]:
                return managed.build(paths, target, offline=offline, jobs=jobs, control=control)

            return await controlled_thread(build_engine)

        for target in managed.select(reference or None):
            progress(f"{'Build' if building else 'Plan'} {target.name}")
            builds.append(await target_result(target))
        return {"status": "built" if building else "planned", "targets": builds}
    raise FinThesisError(f"Unknown system action {key}.")


async def execute(key: str, v: Values, context: ApplicationContext, progress: Progress) -> object:
    if key not in BY_KEY:
        raise FinThesisError(f"Unknown operation {key}.")
    with database_environment(testing=context.testing):
        return await _execute(key, v, context, progress)


async def _execute(key: str, v: Values, context: ApplicationContext, progress: Progress) -> object:
    first, *parts = key.split()
    if first == "markets":
        if parts[0] == "rank":
            return await ranks(parts[1], v, context, progress)
        return await markets(parts[0], v, context, progress)
    if first in {"pipeline", "acquisition", "normalize", "merge", "convert"}:
        return await workflow(key, v, context, progress)
    return await system(key, v, context, progress)
