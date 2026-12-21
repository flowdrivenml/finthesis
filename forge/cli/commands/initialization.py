"""Initialize selected workspace services."""

import argparse
import asyncio
from dataclasses import asdict

from forge.cli.environment import add_database_options
from forge.markets.capabilities import EXCHANGES, MARKETS
from forge.markets.initialization import initialize
from forge.markets.models import array, obj
from forge.markets.ranking.workflow import reason
from forge.markets.readiness import ensure_metadata
from forge.markets.service import collect
from forge.shared.database.connection import database_dsn
from forge.shared.database.migrations import migrate_testing_database
from forge.shared.database.status import require_initialized_production
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.terminal.markets import MarketCollectionDisplay, render_workflow_result
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    add_database_options(parser)
    parser.add_argument("--silent", action="store_true")
    parser.add_argument(
        "--exchange",
        choices=EXCHANGES,
        action="append",
        help="Synchronize catalogue metadata only for this exchange (repeatable).",
    )
    parser.add_argument(
        "--market",
        choices=MARKETS,
        action="append",
        help="Synchronize catalogue metadata only for this market (repeatable).",
    )
    parser.add_argument(
        "--missing",
        action="store_true",
        help="Catalogue only. Reuse certified scopes up to 24 hours old.",
    )
    parser.set_defaults(service_handler=run)


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    from forge.cli.commands.markets import emit

    stages: list[dict[str, object]] = []
    value: dict[str, object]
    active_stage = "directories"
    display = MarketCollectionDisplay(
        context.error_console, silent=arguments.silent or arguments.as_json
    )

    def stage(message: str) -> None:
        display.reported.clear()
        if not display.silent:
            context.error_console.print(message, style="ft.heading")

    async def run_stages(dsn: str) -> dict[str, object]:
        if not (arguments.market or arguments.exchange or arguments.missing):
            return await initialize(
                dsn, context.paths, context.settings.http, progress=display.update, stage=stage
            )
        stage("Market catalogue")
        if arguments.missing:
            result = await ensure_metadata(
                dsn,
                context.settings.http,
                exchanges=arguments.exchange,
                markets=arguments.market,
                progress=display.update,
            )
            if result["cached"]:
                stage("Cached · " + ", ".join(map(str, array(result["cached"]))))
        else:
            result = await collect(
                dsn,
                context.settings.http,
                metadata=True,
                exchanges=arguments.exchange,
                markets=arguments.market,
                progress=display.update,
            )
        return {
            "schema_version": 1,
            "status": result["status"],
            "stages": [{"stage": "catalogue", **result}],
            "rankings": [],
        }

    with WorkspaceOwnership(context.paths), display:
        try:
            context.paths.ensure_application_directories()
            stages.append({"stage": "directories", "status": "complete"})
            active_stage = "migrations"
            if context.testing:
                dsn = database_dsn(context.paths.root)
                migration = migrate_testing_database(dsn=dsn)
                stages.append({"stage": "migrations", "status": "complete", **asdict(migration)})
            else:
                require_initialized_production(context.paths.root)
                dsn = database_dsn(context.paths.root)
            active_stage = "catalogue"
            value = asyncio.run(run_stages(dsn))
            stages.extend(obj(item) for item in array(value.pop("stages", [])))
        except Exception as error:
            stages.append(
                {
                    "stage": active_stage,
                    "status": "failed",
                    "error": reason(error),
                }
            )
            value = {
                "schema_version": 1,
                "status": "failed",
                "rankings": [
                    {
                        "policy": name,
                        "status": "failed",
                        "error": "Initialization prerequisite failed; see stages.",
                    }
                    for name in ("turnover", "volume")
                ],
            }
    value["stages"] = stages
    if arguments.as_json:
        emit(context, value, True)
    else:
        render_workflow_result(context.console, "Initialization", value)
    return 130 if value["status"] == "cancelled" else 0 if value["status"] == "complete" else 1
