"""A research notebook for one paper.

Everything a source sent is written as Markdown text with its markup characters
replaced by entities, so none of it can become code, HTML, math or a link.
"""

import json
import os
from contextlib import ExitStack, suppress
from pathlib import Path

from forge.lab import projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from . import cite
from .models import Paper

_MARKUP = frozenset("\\`*_[]<>#!|~{}$&")
_SECTIONS = ("Question", "Data", "Method", "Results")


def plain(value: str) -> str:
    """Text that Markdown shows exactly as written."""
    line = " ".join(value.split())
    return "".join(f"&#{ord(c)};" if c in _MARKUP else c for c in line)


def cells(paper: Paper) -> list[str]:
    facts = [f"# {plain(paper.title)}"]
    if paper.authors:
        facts.append(plain("; ".join(paper.authors)))
    facts.append(f"Paper: {plain(paper.links[0].url)}")
    if paper.abstract:
        facts.append(f"## Abstract\n\n{plain(paper.abstract)}")
    facts.append(f"## Citation\n\n{plain(cite.text(paper))}")
    return ["\n\n".join(facts), *(f"## {name}" for name in _SECTIONS)]


def _marimo(texts: list[str]) -> str:
    # repr() gives a Python string literal, whatever the text holds.
    body = "".join(
        f"@app.cell\ndef _(mo):\n    mo.md(\n        {text!r}\n    )\n    return\n\n\n"
        for text in texts
    )
    return (
        "import marimo\n\napp = marimo.App()\n\n\n"
        "@app.cell\ndef _():\n    import marimo as mo\n\n    return (mo,)\n\n\n"
        f'{body}if __name__ == "__main__":\n    app.run()\n'
    )


def _jupyter(texts: list[str]) -> str:
    content: dict[str, object] = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": projects.RESEARCH_KERNEL},
        "cells": [
            {"id": f"paper-{n}", "cell_type": "markdown", "metadata": {}, "source": text}
            for n, text in enumerate(texts)
        ],
    }
    return json.dumps(content, indent=2) + "\n"


def create(paths: ProjectPaths, selector: str, name: str, editor: Editor, paper: Paper) -> Path:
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
            projects.publish_exclusive(inside, destination.name, write(cells(paper)))
        except FileExistsError:
            raise FinThesisError("A notebook with this name already exists.") from None
    return destination
