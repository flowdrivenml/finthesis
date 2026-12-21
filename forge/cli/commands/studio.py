"""Studio is optional in lightweight installations."""

import argparse
import asyncio
import json

from forge.cli.environment import add_database_options
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Print a one-use, two-minute local link without opening a browser.",
    )
    parser.add_argument(
        "--port", type=int, help="Require this loopback port. Omit for automatic selection."
    )
    add_database_options(parser)
    doctor = parser.add_subparsers(dest="studio_action").add_parser(
        "doctor", help="Check installed Studio and Research components."
    )
    add_database_options(doctor)
    doctor.add_argument(
        "--smoke-test", action="store_true", help="Execute an isolated disposable notebook."
    )
    parser.set_defaults(service_handler=run)


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    if arguments.studio_action == "doctor":
        from forge.studio.doctor import checks, smoke

        report = checks(context)
        ok = not {"missing", "repair", "unavailable"}.intersection(report.values())
        if arguments.smoke_test:
            if report["kernel"] != "ready":
                raise FinThesisError("Install the managed kernel with ./install.sh first.")
            smoke()
            report["smoke"] = "passed"
        if not ok:
            report["repair"] = (
                "Run ./install.sh without --minimal and check ft database status in the selected environment."
            )
        if arguments.as_json:
            print(json.dumps(report))
        else:
            for name, value in report.items():
                print(f"{name:<25} {value}")
        return 0 if ok else 1
    if arguments.as_json:
        raise FinThesisError("Use ft --json studio doctor for a diagnostic report.")
    if arguments.port is not None and not 1 <= arguments.port <= 65535:
        raise FinThesisError("Choose a port between 1 and 65535.")
    try:
        from forge.studio.server import serve
    except ImportError as exc:
        raise FinThesisError("Studio is unavailable. Run ./install.sh without --minimal.") from exc
    try:
        asyncio.run(serve(context, port=arguments.port, browser=not arguments.no_browser))
    except KeyboardInterrupt:
        return 0
    return 0
