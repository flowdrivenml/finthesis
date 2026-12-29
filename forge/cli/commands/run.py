"""``ft run``: the same run as Studio's button, from a terminal."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from forge.cli.environment import add_database_options
from forge.lab import projects
from forge.lab.programs import manifest, runs, worker
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

DESCRIPTION = """\
Run a program of a project: a folder with a finthesis.toml. Give its name, or
run this inside its folder. The run is kept, and Studio shows it in the same list.
This is not `ft runs`, which lists the data pipeline's executions.
"""


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = DESCRIPTION
    parser.add_argument("program", nargs="?", help="The program's name or folder.")
    parser.add_argument("--project", help="The project, when two have a program of this name.")
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Print the kept record as JSON; the program's output goes to stderr.",
    )
    add_database_options(parser)
    parser.set_defaults(service_handler=run)


def _all(context: ApplicationContext) -> list[tuple[projects.Project, manifest.Program]]:
    return [
        (project, program)
        for project in projects.discover(context.paths).projects
        for program in manifest.discover(project)[0]
    ]


def _here(context: ApplicationContext) -> tuple[projects.Project, str]:
    folder = Path.cwd().resolve()
    inside = next((f for f in (folder, *folder.parents) if (f / manifest.FILE).is_file()), None)
    if inside is None:
        raise FinThesisError(
            f"There is no {manifest.FILE} here. Give a program's name, or go to its folder."
        )
    found = projects.discover(context.paths).projects
    # An imported folder used where it is belongs to its own project.
    for project in sorted(found, key=lambda p: not inside.is_relative_to(p.directory)):
        if identity := manifest.identity_of(project, inside):
            return project, identity
    raise FinThesisError(
        "This folder is not in a FinThesis project, so there is nowhere to keep the run. "
        "The README in the folder says how to run it without FinThesis."
    )


def select(
    context: ApplicationContext, name: str | None, project: str | None
) -> tuple[projects.Project, str]:
    if name is None:
        return _here(context)
    chosen = projects.resolve(context.paths, project).id if project else None
    matches = [
        (p, program)
        for p, program in _all(context)
        if name in (program.name, program.id, program.folder.name)
        and (chosen is None or p.id == chosen)
    ]
    if len(matches) > 1:
        cwd = Path.cwd().resolve()
        matches = [m for m in matches if cwd.is_relative_to(m[0].directory)] or matches
    if not matches:
        known = ", ".join(sorted({program.name for _, program in _all(context)})) or "none"
        raise FinThesisError(f"No program named {name}. Programs: {known}.")
    if len(matches) > 1:
        where = ", ".join(f"{p.name}/{program.id}" for p, program in matches)
        raise FinThesisError(f"{name} is in more than one place: {where}. Add --project.")
    return matches[0][0], matches[0][1].id


def _line(handle: int) -> bytes:
    """The worker's first line, leaving the output after it unread."""
    line = b""
    while not line.endswith(b"\n") and (byte := os.read(handle, 1)):
        line += byte
    return line


def run(arguments: argparse.Namespace, context: ApplicationContext) -> int:
    project, identity = select(context, arguments.program, arguments.project)
    if warning := worker.low_disk(project):
        print(f"Warning: {warning}", file=sys.stderr)
    child = subprocess.Popen(
        worker.command(context, project, identity, echo=True),
        stdout=subprocess.PIPE,
        env=worker.process_environment(),
    )
    assert child.stdout
    said: dict[str, object] = {}
    output = sys.stderr.buffer if arguments.as_json else sys.stdout.buffer
    # Ctrl-C reaches the worker too: it stops the program and keeps the run.
    while True:
        try:
            if not said:
                line = _line(child.stdout.fileno())
                said = json.loads(line) if line else {"refused": "The run did not start."}
            while chunk := os.read(child.stdout.fileno(), 65536):
                output.write(chunk)
                output.flush()
            code = child.wait()
            break
        except KeyboardInterrupt:
            continue
    if "refused" in said:
        raise FinThesisError(str(said["refused"]))
    record = runs.load(project, identity, int(said["number"]))  # type: ignore[arg-type]
    if arguments.as_json:
        print(record.model_dump_json(indent=2))
    else:
        _summary(record)
    return code


def _summary(record: runs.ProgramRun) -> None:
    words = {
        "finished": "finished",
        "failed": "failed",
        "build_failed": "did not build",
        "stopped": "was stopped",
        "no_result": "wrote no result",
    }
    print(f"\nRun {record.number} of {record.name} {words.get(record.outcome, record.outcome)}.")
    if problem := record.problem:
        print(problem.detail)
        if problem.file:
            print(f"In {problem.file}" + (f", line {problem.line}." if problem.line else "."))
    for warning in record.warnings:
        print(f"Warning: {warning}")
    if record.build_seconds is not None:
        print(f"Build: {record.build_seconds:.2f} s")
    if record.seconds is not None:
        memory = f", at most {record.peak_memory / 1024**2:.0f} MB" if record.peak_memory else ""
        print(f"Run: {record.seconds:.2f} s{memory}")
    for result in record.results:
        print(f"Result: {result.name}, {result.bytes:,} bytes")
