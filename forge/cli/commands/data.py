"""``ft data``: the new registry."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from rich.markup import escape

from forge.cli.environment import add_database_options
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    add_database_options(parser)
    actions = parser.add_subparsers(dest="data_action", required=True)
    add = actions.add_parser("add", help="Add a file, a folder or an adapter's dataset folder.")
    add.add_argument("path", type=Path)
    add.add_argument("--name", help="Such as binance/btcusdt-perp/trades.")
    add.add_argument("--type", help="trades, depth, bars, ...")
    add.add_argument("--source", dest="origin", help="Where the data is from, such as binance.")
    add.add_argument(
        "--copy", action="store_true", help="Copy the files instead of pointing at them."
    )
    actions.add_parser("list", help="List the datasets.")
    show = actions.add_parser("show", help="Show one dataset, its versions and files.")
    show.add_argument("name")
    check = actions.add_parser("check", help="Look at the files again.")
    check.add_argument("name", nargs="?")
    check.add_argument("--full", action="store_true", help="Compare fingerprints, not only sizes.")
    remove = actions.add_parser("remove", help="Take a dataset off the list. Files stay.")
    remove.add_argument("name")
    remove.add_argument("--kind", choices=("raw", "canonical"))
    actions.add_parser("rebuild", help="Make the database again from the dataset folders.")
    actions.add_parser("old", help="List the current registry's datasets, without changing them.")
    for action in actions.choices.values():
        add_database_options(action)
    parser.set_defaults(service_handler=run)


def _run(arguments: argparse.Namespace, context: ApplicationContext) -> tuple[Any, list[str]]:
    """The result for --json, and the same in lines for a person."""
    from forge.datastore.store import Store

    store = Store(context.paths)
    action = arguments.data_action
    if action == "add":
        added = store.add(
            arguments.path,
            name=arguments.name,
            type=arguments.type,
            origin=arguments.origin,
            copy=arguments.copy,
        )
        d = added.dataset
        line = f"{'Added' if added.changed else 'Nothing new in'} {d.kind} {d.name}, version {d.latest.version}."
        return {
            "name": d.name,
            "kind": d.kind,
            "version": d.latest.version,
            "changed": added.changed,
            "warnings": added.warnings,
        }, [line, *added.warnings]
    if action == "list":
        entries = store.entries()
        return [e._asdict() for e in entries], [
            f"{e.name}  {e.kind}  v{e.version}  {e.type}  {e.bytes} bytes  {e.state}"
            for e in entries
        ] or ["No datasets yet. Add one with `ft data add`."]
    if action == "show":
        d = store.load(arguments.name)
        lines = [f"{d.name}  {d.kind}  {d.format}  from {d.source}"]
        for version in d.versions:
            lines.append(f"version {version.version}  {store.state(d, version)}")
            lines += [f"  {store.location(d, f)}" for f in version.files]
        return d.model_dump(mode="json"), lines
    if action == "check":
        found = store.check(arguments.name, full=arguments.full)
        return [dict(zip(("kind", "name", "version", "state"), f, strict=True)) for f in found], [
            f"{name}  {kind}  v{version}  {state}" for kind, name, version, state in found
        ]
    if action == "remove":
        kind = store.remove(arguments.name, arguments.kind)
        return {"name": arguments.name, "kind": kind}, [
            f"Removed {kind} {arguments.name} from the list. Your files stay where they are."
        ]
    if action == "rebuild":
        count = store.rebuild()
        return {"datasets": count}, [f"Rebuilt the list: {count} datasets."]
    from forge.datastore.old import old_datasets

    old = asyncio.run(old_datasets(context.paths))
    return [o._asdict() for o in old], [f"{o.name}  old ({o.stage})  {o.state}" for o in old] or [
        "The current registry holds no datasets."
    ]


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    try:
        result, lines = _run(arguments, context)
    except (FinThesisError, OSError) as error:
        if arguments.as_json:
            print(json.dumps({"schema_version": 1, "error": {"message": str(error)}}))
        else:
            context.error_console.print(escape(str(error)), style="ft.failure")
        return 1
    if arguments.as_json:
        print(json.dumps({"schema_version": 1, "result": result}))
    else:
        for line in lines:
            context.console.print(escape(line), highlight=False, soft_wrap=True)
    return 0
