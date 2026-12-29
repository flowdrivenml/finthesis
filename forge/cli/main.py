"""FinThesis command-line entry point."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Callable, Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from pydantic import ValidationError

from forge.cli.commands.config import show_config
from forge.cli.commands.data import configure as configure_data
from forge.cli.commands.doctor import configure as configure_doctor
from forge.cli.commands.doctor import run_doctor
from forge.cli.commands.engine import configure as configure_engine
from forge.cli.commands.environments import configure as configure_environments
from forge.cli.commands.instruments import configure as configure_instruments
from forge.cli.commands.practice import configure as configure_practice
from forge.cli.commands.practice import run as run_practice
from forge.cli.commands.research import configure as configure_research
from forge.cli.commands.run import configure as configure_run
from forge.cli.commands.studio import configure as configure_studio
from forge.cli.commands.template import configure as configure_template
from forge.cli.help import HelpParser
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.shared.terminal.console import create_console
from forge.shared.terminal.spacing import terminal_spacing
from forge.startup.context import ApplicationContext, build_context


class _Arguments(argparse.Namespace):
    """Typed namespace populated by the argument parser."""

    service_handler: Callable[[argparse.Namespace, ApplicationContext], int] | None = None
    project_root: Path | None = None
    config_file: Path | None = None
    as_json: bool = False
    command: str | None = None
    config_command: str | None = None
    testing: bool = False
    production: bool = False


def _application_version() -> str:
    try:
        return version("finthesis")
    except PackageNotFoundError:
        return "uninstalled"


_STUDIO = "The old storage was removed. "
_DATA = _STUDIO + "Use Get data and My data in ft studio, or ft data."
_PREPARE = _STUDIO + "Nothing is prepared first: add files with ft data add, or in My data."
_INSTRUMENTS = _STUDIO + "Use ft instruments, or Instruments in ft studio."

# What the commands of the old storage were, and what to do instead.
REMOVED = {
    "acquisition": _DATA,
    "datasets": _DATA,
    "storage": _DATA,
    "normalize": _PREPARE,
    "merge": _PREPARE,
    "convert": _PREPARE,
    "pipeline": _PREPARE,
    "markets": _INSTRUMENTS,
    "catalog": _INSTRUMENTS,
    "init": _STUDIO + "Nothing needs setting up: open ft studio.",
    "database": _STUDIO + "There is no database to manage; your old file is left as it is.",
    "runs": _STUDIO + "Past runs are under Run history in ft studio.",
}


def _removed(tokens: Sequence[str]) -> str | None:
    """The old command these words ask for, past the global options."""
    words = iter(tokens)
    for word in words:
        if word in ("--project-root", "--config"):
            next(words, None)
        elif not word.startswith("-"):
            if word == "data" and next(words, None) == "old":
                return "The old storage was removed. Use: ft data list"
            return REMOVED.get(word)
    return None


def build_parser() -> HelpParser:
    """Build the root command parser."""
    parser = HelpParser(
        prog="ft",
        description="Market data, research notebooks and Studio.",
        allow_abbrev=False,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_application_version()}",
        help="Show the installed FinThesis version.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        metavar="PATH",
        help="Select the FinThesis workspace root.",
    )
    parser.add_argument(
        "--config",
        dest="config_file",
        type=Path,
        metavar="PATH",
        help="Override the Forge application TOML.",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit command results and runtime errors as plain JSON.",
    )

    commands = parser.add_subparsers(dest="command")

    configure_studio(
        commands.add_parser("studio", help="Open FinThesis Studio in a local browser.")
    )
    configure_research(commands.add_parser("research", help="Manage local research projects."))
    configure_template(commands.add_parser("template", help="Manage local notebook templates."))
    configure_environments(commands.add_parser("env", help="Manage isolated Python environments."))
    configure_practice(
        commands.add_parser("practice", help="Suggest cards to Practice. Never answers for you.")
    )
    configure_instruments(
        commands.add_parser("instruments", help="The list of everything that can be traded.")
    )

    configure_engine(
        commands.add_parser("engine", help="Build and inspect approved managed engines.")
    )

    configure_data(
        commands.add_parser("data", help="Add, list and check your datasets.")
    )

    configure_run(commands.add_parser("run", help="Run a program of a project."))
    configure_doctor(
        commands.add_parser(
            "doctor", help="Check Python, the Engine and storage."
        )
    )

    config_parser = commands.add_parser(
        "config",
        help="Inspect application configuration.",
        allow_abbrev=False,
    )
    config_commands = config_parser.add_subparsers(
        dest="config_command",
        required=True,
    )
    config_commands.add_parser(
        "show",
        help="Show effective application settings.",
        allow_abbrev=False,
    )

    parser.bind_help()
    return parser


def _validation_message(error: ValidationError) -> str:
    """Format field diagnostics without including submitted input values."""
    messages: list[str] = []

    for detail in error.errors(
        include_input=False,
        include_context=False,
        include_url=False,
    ):
        location = ".".join(str(part) for part in detail["loc"])
        messages.append(f"{location or 'configuration'}: {detail['msg']}")

    return "Invalid configuration:\n" + "\n".join(messages)


def _emit_error(message: str, *, as_json: bool) -> None:
    if as_json:
        print(
            json.dumps(
                {
                    "schema_version": 1,
                    "error": {"message": message},
                },
            ),
            file=sys.stderr,
        )
        return

    create_console(stderr=True).print(
        message,
        style="ft.failure",
    )


def main(argv: Sequence[str] | None = None, *, context: ApplicationContext | None = None) -> int:
    """Run the command-line interface."""
    parser = build_parser()
    arguments = _Arguments()
    tokens = sys.argv[1:] if argv is None else argv
    if message := _removed(tokens):
        _emit_error(message, as_json="--json" in tokens)
        return 2
    with terminal_spacing(enabled="--json" not in tokens):
        parser.parse_args(tokens, namespace=arguments)
        if arguments.testing and arguments.production:
            parser.error("--testing and --production are mutually exclusive.")
        if context is not None and arguments.testing != context.testing:
            parser.error("The command environment differs from the prepared application context.")
    with (
        database_environment(testing=arguments.testing),
        terminal_spacing(enabled=not arguments.as_json),
    ):
        return _dispatch(parser, arguments, context=context)


def _dispatch(
    parser: HelpParser, arguments: _Arguments, *, context: ApplicationContext | None = None
) -> int:

    if arguments.command is None:
        parser.print_root_help(arguments)
        return 0

    try:
        if arguments.command == "doctor":
            return run_doctor(
                project_root=arguments.project_root,
                config_file=arguments.config_file,
                testing=arguments.testing,
                as_json=arguments.as_json,
            )
        # The person's own file: no workspace or database is needed.
        if arguments.command == "practice":
            return run_practice(arguments)
        context = context or build_context(
            project_root=arguments.project_root,
            config_file=arguments.config_file,
            testing=arguments.testing,
        )

        if arguments.service_handler is not None:
            return arguments.service_handler(arguments, context)

        if arguments.command == "config" and arguments.config_command == "show":
            show_config(context, as_json=arguments.as_json)
            return 0
        parser.error("Unsupported command.")
    except KeyboardInterrupt:
        _emit_error(
            "Command interrupted. Inspect the retained run receipt for recovery.",
            as_json=arguments.as_json,
        )
        return 130
    except tomllib.TOMLDecodeError:
        _emit_error(
            "Invalid TOML configuration; inspect the named file.", as_json=arguments.as_json
        )
        return 2
    except json.JSONDecodeError:
        _emit_error(
            "Invalid JSON document; inspect the submitted batch, receipt or authoritative manifest.",
            as_json=arguments.as_json,
        )
        return 2
    except ValidationError as exc:
        _emit_error(
            _validation_message(exc),
            as_json=arguments.as_json,
        )
        return 2
    except (FinThesisError, OSError, UnicodeError) as exc:
        _emit_error(str(exc), as_json=arguments.as_json)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
