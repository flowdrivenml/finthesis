"""What went wrong, in plain words, only where it is certain. The original stays."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .runs import RunProblem


@dataclass(frozen=True)
class Diagnostic:
    """One error from Cargo's JSON messages."""

    message: str
    code: str
    file: str
    line: int | None
    column: int | None
    rendered: str


# Rust's error codes whose meaning is always the same.
_RUST = {
    "E0382": "A value was used after it was moved.",
    "E0384": "A value that is not `mut` was given a second value.",
    "E0425": "A name is used that does not exist here.",
    "E0432": "An import does not exist.",
    "E0433": "A name before `::` is not known here.",
    "E0499": "A value was borrowed as changeable twice at the same time.",
    "E0502": "A value was borrowed for reading and for changing at the same time.",
    "E0505": "A value was moved while it was still borrowed.",
    "E0596": "A value that is not `mut` was borrowed for changing.",
    "E0599": "A method or item does not exist for this type.",
}
_PANIC = re.compile(r"panicked at (?:'[^\n]*', )?([^\s:'][^:\n]*\.rs):(\d+):(\d+)")
_PYTHON = re.compile(r'File "([^"\n]+)", line (\d+)')
_SQL = re.compile(r"^SQL error: (?:(.+?), line (\d+): )?(.*)", re.M)
_SIGNALS = {6: "It stopped itself (signal 6).", 11: "It reached memory it may not (signal 11)."}


def build(diagnostics: Sequence[Diagnostic], log: str) -> RunProblem:
    if diagnostics:
        first = diagnostics[0]
        more = (
            f" There are {len(diagnostics)} errors; this is the first."
            if len(diagnostics) > 1
            else ""
        )
        return RunProblem(
            title="It didn’t build",
            detail=(_RUST.get(first.code, "") + more).strip(),
            file=first.file,
            line=first.line,
            column=first.column,
            original=first.rendered.strip()[:8000],
        )
    detail = ""
    if "--locked was passed" in log:
        detail = (
            "Cargo.toml asks for something Cargo.lock does not have. Run "
            "`cargo generate-lockfile` in the program's folder, then run again."
        )
    elif re.search(r"Couldn't resolve host|failed to download|spurious network error", log):
        detail = "Cargo could not download a package. Check the internet connection."
    return RunProblem(title="It didn’t build", detail=detail, original=_tail(log))


def _tail(log: str) -> str:
    return "\n".join(log.rstrip().splitlines()[-30:])[-8000:]


def run(folder: Path, language: str, exit_code: int, signal: int | None, log: str) -> RunProblem:
    problem = RunProblem(title="It stopped with an error", original=_tail(log))
    if re.search(r"memory allocation of \d+ bytes failed|^MemoryError", log, re.M):
        problem.detail = "It asked for more memory than it could get."
    elif "No space left on device" in log:
        problem.detail = "The disk is full."
    elif signal == 9:
        problem.detail = "The system ended it (signal 9). This often happens when memory runs out."
    elif signal is not None:
        problem.detail = _SIGNALS.get(signal, f"A signal ended it (signal {signal}).")
    elif language == "sql" and (found := _SQL.search(log)):
        problem.file, problem.line = found[1] or "", int(found[2]) if found[2] else None
        problem.detail = found[3][:400]
        return problem
    elif found := _PANIC.search(log):
        if (folder / found[1]).is_file():
            problem.detail = "The program panicked."
            problem.file, problem.line, problem.column = found[1], int(found[2]), int(found[3])
    elif language == "python":
        for name, line in reversed(_PYTHON.findall(log)):
            path = Path(name)
            if path.is_relative_to(folder):
                problem.file, problem.line = path.relative_to(folder).as_posix(), int(line)
                break
    if not problem.detail:
        problem.detail = f"The program ended with code {exit_code}."
    return problem
