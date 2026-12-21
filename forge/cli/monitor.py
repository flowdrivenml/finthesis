"""Opt-in native Engine monitoring for interactive CLI executions."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Coroutine
from typing import Any

from forge.orchestration.registry import status_of
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def add_monitor(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--tui",
        action="store_true",
        help="Observe Rust processing in this terminal. Requires interactive input and output.",
    )


def validate_monitor(args: argparse.Namespace, context: ApplicationContext) -> None:
    """Reject incompatible opt-ins before allocating a run or preparing any files."""
    if not getattr(args, "tui", False):
        return
    if args.as_json:
        raise FinThesisError("--tui cannot be combined with --json.")
    if getattr(args, "dry_run", False) or getattr(args, "stop_after", None):
        raise FinThesisError("--tui requires execution. Remove --dry-run or --stop-after.")
    if context.settings.presentation.mode == "silent":
        raise FinThesisError("--tui requires presentation.mode = 'progress'.")
    if os.getenv("TERM") == "dumb" or not all(
        stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)
    ):
        raise FinThesisError(
            "--tui requires an interactive terminal. Omit --tui when piping or redirecting."
        )


def run_inline(
    context: ApplicationContext,
    operation: str,
    execute: Callable[[], Coroutine[Any, Any, dict[str, Any]]],
) -> dict[str, Any]:
    """Bind the observer to the same event loop and task as the supervised execution."""
    from forge.historical.engine.monitor import observe

    async def run() -> dict[str, Any]:
        async with observe(context.paths, operation, "inline") as session:
            result = await execute()
            if session:
                state = status_of(result, "run")
                session.finish(state == "completed", state)
        if session and session.warning:
            context.error_console.print(session.warning, markup=False)
        return result

    try:
        return asyncio.run(run())
    except asyncio.CancelledError as error:
        # The observer's cancel control requests task cancellation, just like Ctrl+C.
        raise KeyboardInterrupt from error
