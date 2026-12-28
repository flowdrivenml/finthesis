"""The list of instruments: refresh it, search it, show one."""

import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import cast

import polars as pl

from forge.instruments import details, query, store
from forge.instruments.model import COLUMNS, EXCHANGES, HISTORY, TYPES
from forge.instruments.refresh import ExchangeResult, names, refresh
from forge.instruments.values import parse
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext


def configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="instruments_action", required=True)
    update = commands.add_parser(
        "refresh", help="Get the list from the exchanges. Free, no account."
    )
    update.add_argument(
        "exchanges",
        nargs="*",
        help=f"Any of: {', '.join(EXCHANGES)}, or an exchange CCXT has. Default: all on the list.",
    )
    listing = commands.add_parser("list", help="Search the saved list.", allow_abbrev=False)
    listing.add_argument("--search", default="", help="A symbol, coin or exchange.")
    listing.add_argument("--exchange")
    listing.add_argument("--type", choices=TYPES)
    listing.add_argument("--limit", type=int, default=50)
    show = commands.add_parser("show", help="Every detail of one instrument.", allow_abbrev=False)
    show.add_argument("exchange")
    show.add_argument("section", help="The exchange's own part of its list, such as linear.")
    show.add_argument("symbol")
    explain = commands.add_parser(
        "details", help="What a detail means, in plain words.", allow_abbrev=False
    )
    explain.add_argument("search", nargs="*", help="A word, such as leverage.")
    parser.set_defaults(service_handler=run)


def _plain(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M UTC")
    return str(value)


def _known(root: Path, exchange: str | None) -> None:
    if exchange and exchange not in (shown := store.shown(root)):
        raise FinThesisError(f"Unknown exchange: {exchange}. Choose from {', '.join(shown)}.")


def _report(root: Path, result: ExchangeResult) -> None:
    label = store.shown(root).get(result.exchange, result.exchange)
    if result.message:
        print(f"{label}: {result.message}")
        return
    counts = ", ".join(f"{count} {kind}" for kind, count in sorted(result.types.items()))
    print(f"{label}: {counts or 'nothing'}  ({result.seconds:.1f}s)")
    for section in result.sections:
        changes = [
            f"{count} {what}"
            for count, what in (
                (section.added, "new"),
                (section.changed, "changed"),
                (section.gone, "gone"),
                (section.skipped, "unreadable and skipped"),
            )
            if count
        ]
        if not section.ok:
            print(f"  {section.section}: {section.message} Its older list was kept.")
        elif changes:
            print(f"  {section.section}: {', '.join(changes)}")


def _explain(search: list[str], *, as_json: bool) -> int:
    """The details whose name, explanation, topic or original name has every word."""
    words = [word.lower() for word in search]
    found: list[dict[str, object]] = []
    for detail in details.catalogue().details.values():
        originals = {e: [n.field for n in names] for e, names in detail.fields.items()}
        own = [name for names in originals.values() for name in names]
        text = " ".join([detail.name, detail.about, detail.topic, detail.id, *own]).lower()
        if all(word in text for word in words):
            found.append({"name": detail.name, "about": detail.about, "originals": originals})
    if as_json:
        print(json.dumps(found, ensure_ascii=False))
    elif not found:
        print("No detail has these words.")
    else:
        for item in found:
            print(f"{item['name']}\n  {item['about']}.")
            for exchange, names in cast("dict[str, list[str]]", item["originals"]).items():
                print(f"  {EXCHANGES[exchange]}: {', '.join(names)}")
    return 0


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    root = context.paths.data_root
    if arguments.instruments_action == "details":
        return _explain(arguments.search, as_json=arguments.as_json)
    if arguments.instruments_action == "refresh":
        chosen = names(arguments.exchanges, root, context.paths)
        results = asyncio.run(
            refresh(
                root,
                chosen,
                settings=context.settings.http,
                done=None if arguments.as_json else partial(_report, root),
                paths=context.paths,
            )
        )
        if arguments.as_json:
            print(json.dumps([asdict(result) for result in results]))
        return 0 if all(result.ok for result in results) else 1
    _known(root, arguments.exchange)
    if arguments.instruments_action == "list":
        found = query.filtered(
            query.table(root, arguments.exchange), search=arguments.search, type=arguments.type
        ).sort("coin", "exchange", "type", "symbol", nulls_last=True)
        shown = found.head(max(arguments.limit, 0))
        columns = ["exchange", "section", "symbol", "type", "status"]
        if arguments.as_json:
            print(json.dumps({"total": found.height, "rows": shown.select(columns).to_dicts()}))
            return 0
        with pl.Config(tbl_rows=-1, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
            if shown.height:
                print(shown.select(columns))
        if found.height:
            print(f"{shown.height} of {found.height} instruments.")
        else:
            print("Nothing found. `ft instruments refresh` gets the list from the exchanges.")
        return 0
    rows = (
        query.table(root, arguments.exchange, history=True)
        .filter((pl.col("section") == arguments.section) & (pl.col("symbol") == arguments.symbol))
        .sort("valid_from")
        .to_dicts()
    )
    if not rows:
        raise FinThesisError("No such instrument in the saved list.")
    current = rows[-1]
    everything = parse(current["everything"])
    if arguments.as_json:
        print(
            json.dumps(
                {
                    "current": {
                        name: _plain(current[name]) for name in COLUMNS if name != "everything"
                    },
                    "everything": everything,
                    "versions": len(rows),
                }
            )
        )
        return 0
    for name in COLUMNS:
        if name not in ("everything", *HISTORY) and current[name] is not None:
            print(f"{name:22} {_plain(current[name])}")
    print(f"{'since':22} {_plain(current['valid_from'])}")
    print("\nEverything the exchange sent:")
    print(json.dumps(everything, indent=2, ensure_ascii=False))
    for old in reversed(rows[:-1]):
        print(f"\nUntil {_plain(old['valid_to'])}: {old['everything']}")
    return 0
