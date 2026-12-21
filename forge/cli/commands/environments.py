"""CLI adapter for shared research environment management."""

import argparse
import json
from pathlib import Path

from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments.management import PYTHONS
from forge.lab.environments.selection import load
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="env_action", required=True)
    commands.add_parser("list", help="List interpreters and project assignments.")
    for action, description in (
        ("create", "Create an isolated research environment."),
        ("duplicate", "Duplicate a managed environment from its exact package set."),
        ("show", "Check dependencies, notebook bindings and package versions."),
        ("packages", "Find installed packages and dependencies."),
        ("install", "Add research packages by name or exact pin."),
        ("update", "Update selected directly added packages."),
        ("remove", "Remove selected directly added packages."),
        ("assign", "Set a project or notebook default."),
        ("export", "Write a portable JSON lock without overwriting an existing file."),
        ("sync", "Create a new environment from an exported lock."),
        ("delete", "Delete an unassigned, unused environment after confirming its name."),
    ):
        command = commands.add_parser(action, help=description, allow_abbrev=False)
        command.add_argument("environment", help="Environment name or ID.")
        if action == "create":
            command.add_argument("--python", choices=PYTHONS, default="3.13")
            command.add_argument("--package", action="append", default=[], dest="packages")
        if action == "duplicate":
            command.add_argument("destination")
        if action in ("install", "update", "remove"):
            command.add_argument("packages", nargs="+")
        if action == "packages":
            command.add_argument("--search", default="")
            command.add_argument(
                "--outdated",
                action="store_true",
                help="Query PyPI for available direct package updates.",
            )
        if action == "assign":
            command.add_argument("project")
            command.add_argument("--notebook")
        if action in ("export", "sync"):
            command.add_argument("lock", type=Path)
        if action in ("create", "install", "update", "remove", "sync", "duplicate"):
            command.add_argument("--offline", action="store_true")
        if action == "delete":
            command.add_argument("--confirm", required=True)
    parser.set_defaults(service_handler=run)


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    paths = context.paths
    action = arguments.env_action
    progress = None if arguments.as_json else context.console.print
    result: object
    if action == "list":
        inventory = env.inventory(paths)
        result = [item.model_dump() for item in inventory]
        if not arguments.as_json:
            for item in inventory:
                print(
                    f"{item.name}  ·  Python {item.python}  ·  {item.count} packages  ·  {item.id}"
                )
            return 0
    elif action in ("create", "sync"):
        if action == "sync" and (
            not arguments.lock.is_file() or arguments.lock.stat().st_size > 1024**2
        ):
            raise FinThesisError("Choose a FinThesis environment lock of at most 1 MiB.")
        record = env.create(
            paths,
            arguments.environment,
            python=getattr(arguments, "python", "3.13"),
            packages=getattr(arguments, "packages", ()),
            lock=env.Lock.model_validate_json(arguments.lock.read_bytes())
            if action == "sync"
            else None,
            offline=arguments.offline,
            progress=progress,
        )
        result = record.model_dump(exclude={"lock"})
    else:
        identity = env.resolve(paths, arguments.environment)
        if action == "duplicate":
            record = env.create(
                paths,
                arguments.destination,
                lock=load(paths, identity).lock,
                offline=arguments.offline,
                progress=progress,
            )
            result = record.model_dump(exclude={"lock"})
        elif action == "show":
            result = env.details(paths, identity).model_dump()
        elif action == "packages":
            items = (
                env.updates(paths, identity)
                if arguments.outdated
                else env.details(paths, identity).packages
            )
            result = [p.model_dump() for p in items if arguments.search.lower() in p.name.lower()]
        elif action == "assign":
            project = projects.resolve(paths, arguments.project)
            env.assign(paths, project, identity, arguments.notebook)
            result = {
                "environment": identity,
                "project": project.id,
                "notebook": arguments.notebook,
            }
        elif action == "export":
            snapshot = load(paths, identity).lock
            with arguments.lock.open("x", encoding="utf-8") as file:
                file.write(snapshot.model_dump_json(indent=2) + "\n")
            result = {"exported": str(arguments.lock)}
        elif action == "delete":
            env.delete(paths, identity, confirm=arguments.confirm)
            result = {"deleted": identity}
        else:
            record = env.change(
                paths,
                identity,
                action,
                arguments.packages,
                offline=arguments.offline,
                progress=progress,
            )
            result = record.model_dump(exclude={"lock"})
    print(json.dumps(result, indent=None if arguments.as_json else 2))
    return 0
