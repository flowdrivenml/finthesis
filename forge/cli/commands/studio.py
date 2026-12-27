"""Studio is optional in lightweight installations."""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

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
    actions = parser.add_subparsers(dest="studio_action")
    doctor = actions.add_parser("doctor", help="Check installed Studio and Research components.")
    add_database_options(doctor)
    doctor.add_argument(
        "--smoke-test", action="store_true", help="Execute an isolated disposable notebook."
    )
    status = actions.add_parser("status", help="Report the Studio instance for this checkout.")
    add_database_options(status)
    stop = actions.add_parser("stop", help="Gracefully stop Studio and managed notebook servers.")
    add_database_options(stop)
    stop.add_argument(
        "--notebooks",
        action="store_true",
        help="Also stop managed notebook servers for the selected environment.",
    )
    stop.add_argument(
        "--all",
        action="store_true",
        help="Stop Studio and managed notebook servers in both environments.",
    )
    stop.add_argument(
        "--force",
        action="store_true",
        help="Force-terminate verified processes that ignore graceful shutdown.",
    )
    stop.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Graceful shutdown period in seconds (default: 30).",
    )
    link = actions.add_parser(
        "link", help="Open Studio with a finthesis:// link filled in. Nothing is imported."
    )
    link.add_argument("url")
    add_database_options(link)
    handler = actions.add_parser("links", help="Let this desktop open finthesis:// links.")
    handler.add_argument("--remove", action="store_true", help="Stop handling them.")
    add_database_options(handler)
    restart = actions.add_parser("restart", help="Gracefully stop and relaunch Studio.")
    add_database_options(restart)
    restart.add_argument(
        "--no-browser",
        action="store_true",
        help="Print a one-use, two-minute local link without opening a browser.",
    )
    restart.add_argument(
        "--port", type=int, help="Require this loopback port. Omit for automatic selection."
    )
    parser.set_defaults(service_handler=run)


def _print_report(
    report: dict[str, Any], *, as_json: bool, render: Callable[[dict[str, Any]], None]
) -> None:
    if as_json:
        print(json.dumps(report))
    else:
        render(report)


def _render_status(report: dict[str, Any]) -> None:
    print(f"State        {report['state']}")
    print(f"Environment  {report['environment']}")
    print(f"Project root {report['project_root']}")
    if report.get("pid"):
        print(f"PID          {report['pid']}")
        print(f"Address      {report['address']}")
        if report.get("uptime_seconds") is not None:
            print(f"Uptime       {report['uptime_seconds']:.0f}s")
    if report.get("advice"):
        print(f"Next         {report['advice']}")
    for notebook in report.get("notebooks", []):
        location = notebook.get("notebook") or notebook["project_dir"]
        suffix = " (orphaned)" if notebook.get("orphaned") else ""
        print(f"Notebook     {notebook['editor']} pid {notebook['pid']} · {location}{suffix}")
    for lock in report.get("blocking_locks", []):
        print(f"Lock held    {lock}")


def _render_stop(report: dict[str, Any]) -> None:
    for studio in report["studios"]:
        outcome = "stopped" if studio["stopped"] else "still running"
        print(
            f"Studio ({studio['environment']}): {outcome}"
            + (f" (pid {studio['pid']})" if studio.get("pid") else "")
        )
        for remaining in studio.get("remaining", []):
            print(f"  Remaining: {remaining}")
    for notebook in report["notebooks"]:
        outcome = "stopped" if notebook["stopped"] else "still running"
        print(f"Notebook {notebook['editor']} pid {notebook['pid']}: {outcome}")


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    if arguments.studio_action == "doctor":
        from forge.studio.doctor import checks, running, smoke

        report = checks(context)
        ok = not {"missing", "repair", "unavailable"}.intersection(report.values())
        if arguments.smoke_test:
            if report["kernel"] != "ready":
                raise FinThesisError("Install the managed kernel with ./install.sh first.")
            smoke()
            report["smoke"] = "passed"
        report.update(running(context))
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
    if arguments.studio_action == "status":
        from forge.studio import lifecycle

        report = lifecycle.status(context.paths.root, context.testing)
        _print_report(report, as_json=arguments.as_json, render=_render_status)
        return 0 if report["state"] in ("running", "stopped") else 1
    if arguments.studio_action == "stop":
        from forge.studio import lifecycle

        if arguments.timeout <= 0:
            raise FinThesisError("Choose a positive --timeout.")
        report = lifecycle.stop(
            context.paths.root,
            context.testing,
            notebooks=arguments.notebooks,
            all_environments=arguments.all,
            timeout=arguments.timeout,
            force=arguments.force,
        )
        _print_report(report, as_json=arguments.as_json, render=_render_stop)
        return 0 if report["stopped"] else 1
    if arguments.studio_action == "restart":
        from forge.studio import lifecycle

        if arguments.port is not None and not 1 <= arguments.port <= 65535:
            raise FinThesisError("Choose a port between 1 and 65535.")
        report = lifecycle.stop(context.paths.root, context.testing, timeout=30.0)
        if not report["stopped"]:
            reasons = [
                str(left.get("reason", ""))
                for studio in report["studios"]
                for left in studio.get("remaining", [])
                if left.get("reason")
            ]
            flag = " --testing" if context.testing else " --production"
            raise FinThesisError(
                "Studio did not stop. "
                + (
                    reasons[0]
                    if reasons
                    else f"Run ft studio stop --force{flag} from {context.paths.root} "
                    "to force-terminate the verified process."
                )
            )
        try:
            from forge.studio.server import serve
        except ImportError as exc:
            raise FinThesisError(
                "Studio is unavailable. Run ./install.sh without --minimal."
            ) from exc
        try:
            asyncio.run(serve(context, port=arguments.port, browser=not arguments.no_browser))
        except KeyboardInterrupt:
            return 0
        return 0
    if arguments.studio_action == "links":
        from forge.studio import links

        if arguments.remove:
            print("Removed." if links.remove() else "finthesis:// links were not registered.")
            return 0
        entry = links.register(str(Path(sys.argv[0]).resolve()), testing=context.testing)
        print(f"Registered. Entry: {entry}\nUndo with ft studio links --remove.")
        return 0
    if arguments.studio_action == "link":
        from forge.studio import links
        from forge.studio.server import serve

        links.leave(context, links.incoming(arguments.url))
        try:
            asyncio.run(serve(context, port=None, browser=True))
        except KeyboardInterrupt:
            return 0
        return 0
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
