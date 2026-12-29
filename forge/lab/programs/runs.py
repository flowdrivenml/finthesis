"""Kept runs: ``<project>/.runs/<program>/<number>/``.

``record.json`` is written once, when a run ends, and made read-only with the
log, the results and the copy of the code. A run goes away only when the person
deletes it. Git ignores the whole folder, and nothing here holds data or keys.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import stat
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from forge.lab import projects
from forge.shared.errors import FinThesisError

from .data import RunData

RUNS = ".runs"
RECORD = "record.json"
STARTED = "started.json"
LOG = "log.txt"
RESULTS = "out"
# How many programs may run at once, in one workspace.
AT_ONCE = 3

type Outcome = Literal[
    "running", "finished", "failed", "build_failed", "stopped", "no_result", "interrupted"
]


class RunProblem(BaseModel):
    title: str
    detail: str = ""
    file: str = ""
    line: int | None = None
    column: int | None = None
    # What the tool itself said.
    original: str = ""


class CodeUsed(BaseModel):
    fingerprint: str = ""
    commit: str = ""
    # Whether these files differ from that commit.
    changed: bool = False
    left_out: list[str] = []


class ResultFile(BaseModel):
    name: str
    bytes: int
    sha256: str


class ProgramRun(BaseModel):
    number: int
    program: str
    name: str
    language: str
    outcome: Outcome
    started: str
    phase: Literal["", "building", "running"] = ""
    finished: str = ""
    seconds: float | None = None
    build_seconds: float | None = None
    # The most memory one process used, when it could be measured.
    peak_memory: int | None = None
    exit_code: int | None = None
    build: list[str] = []
    run: list[str] = []
    data: list[RunData] = []
    code: CodeUsed = CodeUsed()
    tools: dict[str, str] = {}
    computer: dict[str, str] = {}
    results: list[ResultFile] = []
    problem: RunProblem | None = None
    warnings: list[str] = []
    # The process that is doing the run; only while it goes on.
    pid: int | None = None


def key(program: str) -> str:
    """One folder name for a program's id."""
    name = program.replace("/", "~")
    if len(name.encode()) > 100:
        name = name.encode()[:60].decode(errors="ignore") + "~"
        name += hashlib.sha256(program.encode()).hexdigest()[:16]
    return name


def folder(project: projects.Project, program: str) -> Path:
    base = project.directory / RUNS
    target = base / key(program)
    if base.is_symlink() or target.is_symlink():
        raise FinThesisError("The folder of kept runs is a link.")
    return target


def prepare(project: projects.Project, program: str) -> Path:
    target = folder(project, program)
    target.mkdir(parents=True, exist_ok=True)
    ignore = project.directory / RUNS / ".gitignore"
    with suppress(FileExistsError), ignore.open("x") as stream:
        stream.write("# Kept runs stay on this computer.\n*\n")
    return target


def try_lock(file: Path) -> int | None:
    """A lock the system lets go of when its process ends, however it ends."""
    handle = os.open(file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(handle)
        return None
    return handle


@contextmanager
def idle(target: Path) -> Generator[bool]:
    """True, and held, when no run of this program is going on."""
    handle = try_lock(target / "lock")
    try:
        yield handle is not None
    finally:
        if handle is not None:
            os.close(handle)


def numbers(target: Path) -> list[int]:
    if not target.is_dir():
        return []
    return sorted(
        (int(e.name) for e in os.scandir(target) if e.name.isdecimal() and e.is_dir()),
        reverse=True,
    )


def next_number(target: Path) -> int:
    """Numbers are never used again, also after a run was deleted."""
    counter = target / "last"
    last = 0
    with suppress(OSError, ValueError):
        last = int(counter.read_text())
    number = max([last, *numbers(target)]) + 1
    counter.write_text(str(number))
    return number


def write(file: Path, run: ProgramRun, *, final: bool = False) -> None:
    temporary = file.with_name(f".{file.name}.{os.getpid()}.tmp")
    temporary.write_text(run.model_dump_json(indent=2) + "\n", encoding="utf-8")
    if final:
        temporary.chmod(0o444)
        # A link fails when the record is there already: it is never replaced.
        try:
            os.link(temporary, file)
        finally:
            temporary.unlink()
    else:
        os.replace(temporary, file)


def _read(file: Path) -> ProgramRun | None:
    try:
        if stat.S_ISLNK(file.lstat().st_mode) or file.stat().st_size > 4 * 1024**2:
            return None
        return ProgramRun.model_validate_json(file.read_bytes())
    except (OSError, ValidationError):
        return None


def _one(target: Path, number: int, *, free: bool) -> ProgramRun | None:
    where = target / str(number)
    if record := _read(where / RECORD):
        return record
    started = _read(where / STARTED)
    if not started or not free:
        return started
    # Nothing holds the lock: the computer or the run's process stopped under it.
    ended = started.model_copy(
        update={
            "outcome": "interrupted",
            "phase": "",
            "pid": None,
            "problem": RunProblem(
                title="The run was interrupted",
                detail="It ended without saying how, for example because the computer stopped.",
            ),
        }
    )
    with suppress(OSError):
        write(where / RECORD, ended, final=True)
        (where / STARTED).unlink()
        (where / "run.json").unlink(missing_ok=True)
    return ended


def listing(project: projects.Project, program: str) -> list[ProgramRun]:
    target = folder(project, program)
    if not target.is_dir():
        return []
    with idle(target) as free:
        return [run for n in numbers(target) if (run := _one(target, n, free=free))]


def load(project: projects.Project, program: str, number: int) -> ProgramRun:
    target = folder(project, program)
    if target.is_dir():
        with idle(target) as free:
            if run := _one(target, number, free=free):
                return run
    raise FinThesisError("That run is not there.")


def result_file(project: projects.Project, program: str, run: ProgramRun, name: str) -> Path:
    if name not in [item.name for item in run.results]:
        raise FinThesisError("That run has no such result.")
    file = folder(project, program) / str(run.number) / RESULTS / name
    if file.is_symlink() or not file.is_file():
        raise FinThesisError("That result file is gone.")
    return file


def size(where: Path) -> int:
    total = 0
    for base, _, files in os.walk(where):
        for name in files:
            with suppress(OSError):
                total += os.lstat(os.path.join(base, name)).st_size
    return total


def delete(project: projects.Project, program: str, number: int) -> int:
    """Delete one finished run and say how many bytes that freed."""
    run = load(project, program, number)
    if run.outcome == "running":
        raise FinThesisError("Stop the run before deleting it.")
    where = folder(project, program) / str(number)
    freed = size(where)
    shutil.rmtree(where)
    return freed
