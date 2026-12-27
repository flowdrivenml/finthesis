"""The notebook "What happens after a listing?" for one saved news dataset."""

import json
import os
from contextlib import ExitStack, suppress
from pathlib import Path

from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

INTRO = """# What happens after a listing?

This looks at how prices moved after exchanges announced new listings, using
your saved news and your own trade datasets.

It uses `first_seen_at`, the moment Studio first saw each announcement, because
starting from the published time can count a move you could not have known about.

The past does not say what happens next."""


def cells(dataset: str) -> list[tuple[str, str, list[str], str]]:
    """``(kind, source, names used, name defined)``; the source is marimo and Jupyter alike."""
    return [
        ("markdown", INTRO, [], ""),
        (
            "code",
            "import polars as pl\n\n"
            "from forge.lab.news.dataset import load_news, news_info\n"
            "from forge.lab.news.prices import moves\n\n"
            f"info = news_info({dataset!r})\n"
            f'listings = load_news({dataset!r}).filter(pl.col("type") == "Listing")\n'
            'print(info["rows"], "items saved;", listings.height, "listings")\n'
            'print("Times Studio was not checking:", info["gaps"] or "none recorded")',
            [],
            "info, listings, load_news, moves, news_info, pl",
        ),
        (
            "code",
            "# Items published while Studio was not checking were seen late.\n"
            '# Change TIME to "published_at" to include them; results are then\n'
            "# possibly too optimistic.\n"
            'TIME = "first_seen_at"\n'
            "events = (\n"
            '    listings.filter(~pl.col("backfilled")) if TIME == "first_seen_at" else listings\n'
            ")\n"
            'label = "" if TIME == "first_seen_at" else " (possibly too optimistic)"\n'
            'print(events.height, "listings with a usable time" + label)',
            ["listings", "pl"],
            "TIME, events, label",
        ),
        (
            "code",
            "# Only events your trade datasets cover appear here.\n"
            "after = moves(events.to_dicts(), TIME)\n"
            "table = pl.DataFrame(after)\n"
            "table",
            ["TIME", "events", "moves", "pl"],
            "after, table",
        ),
        (
            "code",
            "if not after:\n"
            '    print("No trade data covers these listings. Add trades for those markets first.")\n'
            "else:\n"
            '    for column in ("after_1h_percent", "after_24h_percent"):\n'
            "        values = table[column].drop_nulls()\n"
            "        if len(values):\n"
            '            print(column, "median", round(values.median(), 2), "from", len(values))\n'
            "    if len(after) < 30:\n"
            '        print(f"Only {len(after)} events: too few to conclude anything.")\n'
            "    print(label)",
            ["after", "label", "table"],
            "",
        ),
    ]


def _marimo(dataset: str) -> str:
    body = ""
    for kind, source, used, defined in cells(dataset):
        if kind == "markdown":
            used, source = ["mo"], f"mo.md({source!r})"
        indented = "".join(f"    {line}\n" if line else "\n" for line in source.split("\n"))
        returns = f"    return ({defined},)\n" if defined else "    return\n"
        body += f"@app.cell\ndef _({', '.join(used)}):\n{indented}{returns}\n\n"
    return (
        "import marimo\n\napp = marimo.App()\n\n\n"
        "@app.cell\ndef _():\n    import marimo as mo\n\n    return (mo,)\n\n\n"
        f'{body}if __name__ == "__main__":\n    app.run()\n'
    )


def _jupyter(dataset: str) -> str:
    content: list[dict[str, object]] = []
    for number, (kind, source, _, _) in enumerate(cells(dataset)):
        cell: dict[str, object] = {
            "id": f"news-{number}",
            "cell_type": kind,
            "metadata": {},
            "source": source,
        }
        if kind == "code":
            cell |= {"execution_count": None, "outputs": []}
        content.append(cell)
    return (
        json.dumps(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
                "cells": content,
            },
            indent=2,
        )
        + "\n"
    )


def create(paths: ProjectPaths, selector: str, name: str, editor: Editor, dataset: str) -> Path:
    """Write `notebooks/<name>`; an existing file is never replaced."""
    projects.validate_name(name)
    project = projects.resolve(paths, selector)
    extension, write = (".py", _marimo) if editor == "marimo" else (".ipynb", _jupyter)
    destination = project.directory / "notebooks" / (name + extension)
    with ExitStack() as stack:
        folder = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            os.mkdir("notebooks", dir_fd=folder)
        inside = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        stack.callback(os.close, inside)
        try:
            projects.publish_exclusive(inside, destination.name, write(dataset))
        except FileExistsError:
            raise FinThesisError("A notebook with this name already exists.") from None
    return destination
