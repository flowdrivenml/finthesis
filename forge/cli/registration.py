"""Live registration checkpoints for an interactive CLI, outside SQLite writes."""

import argparse
from typing import TypedDict

from forge.historical.engine.process import Lifecycle
from forge.startup.context import ApplicationContext


class Options(TypedDict, total=False):
    lifecycle: Lifecycle


_PHASES = {
    "engine_evidence": "Receiving Engine publication evidence",
    "index": "Indexing the converted output reference",
    "persist_receipt": "Saving the conversion receipt",
    "register": "Preparing publication registration",
    "register.registry_identity": "Checking the selected SQLite registry",
    "register.metadata_preparation": "Binding file and lineage records",
    "register.sqlite_writer_wait": "Requesting the SQLite writer for atomic registration",
    "register.receipt_persistence": "Saving the registration outcome",
    "register.complete": "Registration complete",
}


def registration_options(args: argparse.Namespace, context: ApplicationContext) -> Options:
    if (
        args.as_json
        or getattr(args, "tui", False)
        or context.settings.presentation.mode == "silent"
        or not context.error_console.is_terminal
    ):
        return {}

    def show(phase: str) -> None:
        if message := _PHASES.get(phase):
            context.error_console.print(message, markup=False)

    return {"lifecycle": show}
