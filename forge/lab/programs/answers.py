"""What can be compared in a project, and what is said beside the comparison.

An answer is a result of a kept run, or a file in the project's ``results/``
folder, such as one a notebook saved. Nothing is run to compare them.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from pydantic import BaseModel, Field

from forge.datastore import results
from forge.lab import projects
from forge.shared.errors import FinThesisError

from . import compare, data, manifest, runs

_SUFFIXES = (".parquet", ".csv", ".json")
_LIKELY_KEYS = ("market", "symbol", "interval", "event_time", "time", "date", "day", "hour")
MEASURES = 5


class ResultRef(BaseModel):
    """One result that can be compared."""

    program: str = Field(default="", max_length=500)
    number: int = 0
    # The result's file name.
    file: str = Field(max_length=200)


class Listed(BaseModel):
    answer: ResultRef
    title: str
    when: str = ""


class Timing(BaseModel):
    title: str
    runs: int
    median: float
    low: float
    high: float


class Speed(BaseModel):
    said: str
    timings: list[Timing] = []


@dataclass(frozen=True)
class _Side:
    title: str
    file: Path
    # Fingerprint of what was read, by "kind:name"; None when not known.
    data: dict[str, str] | None
    run: runs.ProgramRun | None = None


def _is_result(name: str) -> bool:
    """A result file by its name; hidden files and notes about results are not."""
    return (
        name.lower().endswith(_SUFFIXES)
        and not name.startswith(".")
        and not name.endswith(".from.json")
    )


def listed(project: projects.Project) -> list[Listed]:
    found: list[Listed] = []
    for program in manifest.discover(project)[0]:
        done = [r for r in runs.listing(project, program.id) if r.outcome == "finished"]
        for run in done[:5]:
            for item in run.results:
                found.append(
                    Listed(
                        answer=ResultRef(program=program.id, number=run.number, file=item.name),
                        title=f"{program.name}, run {run.number}: {item.name}",
                        when=run.finished,
                    )
                )
    folder = project.directory / results.FOLDER
    if folder.is_dir() and not folder.is_symlink():
        for file in sorted(folder.iterdir())[:200]:
            if _is_result(file.name) and file.is_file() and not file.is_symlink():
                note = results.described(file)
                who = f" from {note['notebook']}" if note else ""
                found.append(
                    Listed(
                        answer=ResultRef(file=file.name),
                        title=f"results/{file.name}{who}",
                        when=str(note["saved"]) if note else "",
                    )
                )
    return found


def _side(project: projects.Project, answer: ResultRef) -> _Side:
    if answer.program:
        run = runs.load(project, answer.program, answer.number)
        if run.outcome != "finished":
            raise FinThesisError("Compare runs that finished.")
        read: dict[str, str] = {}
        for item in run.data:
            read[f"{item.kind}:{data.split(item.id)[0]}"] = item.fingerprint
        return _Side(
            f"{run.name} run {run.number}",
            runs.result_file(project, answer.program, run, answer.file),
            read,
            run,
        )
    folder = project.directory / results.FOLDER
    file = folder / answer.file
    if (
        Path(answer.file).name != answer.file
        or not _is_result(answer.file)
        or folder.is_symlink()
        or file.is_symlink()
        or not file.is_file()
    ):
        raise FinThesisError("That result file is not there.")
    note = results.described(file)
    return _Side(f"results/{file.name}", file, dict(note["data"]) if note else None)


def _sides(project: projects.Project, first: ResultRef, second: ResultRef) -> tuple[_Side, _Side]:
    a, b = _side(project, first), _side(project, second)
    if a.title == b.title:
        b = _Side(f"{b.title} (the other)", b.file, b.data, b.run)
    return a, b


def data_said(a: _Side, b: _Side) -> tuple[bool | None, str]:
    """Whether both read the same data, and the sentence that says so."""
    for side in (a, b):
        if not side.data:
            return None, (
                f"Which data {side.title} was made from is not known. A notebook notes it "
                "with save_result."
            )
    assert a.data is not None and b.data is not None

    def name(key: str) -> str:
        return key.partition(":")[2]

    shared = [k for k in a.data if k in b.data]
    changed = [name(k) for k in shared if a.data[k] != b.data[k]]
    only = [
        f"only {side.title} read {name(k)}"
        for side, other in ((a, b), (b, a))
        for k in side.data or {}
        if k not in (other.data or {})
    ]
    if changed:
        return False, f"They did not read the same data: different files of {', '.join(changed)}."
    if not shared or only:
        return False, f"They did not read the same data: {', '.join(only)}."
    return True, f"Both read the same files of {', '.join(name(k) for k in shared)}."


def columns(
    project: projects.Project, first: ResultRef, second: ResultRef
) -> tuple[compare.Columns, list[str], str]:
    """The columns of both, and the keys and tolerance to start from."""
    a, b = _sides(project, first, second)
    found = compare.columns(a.file, b.file)
    keys: list[str] = []
    tolerance = compare.DEFAULT_TOLERANCE
    for answer in (first, second):
        if not answer.program:
            continue
        with suppress(FinThesisError):
            item = manifest.find(project, answer.program).manifest
            if item and item.compare:
                keys = keys or [k for k in item.compare.keys if k in found.both]
                if item.compare.tolerance is not None:
                    tolerance = format(item.compare.tolerance, "f").rstrip("0").rstrip(".")
    keys = keys or [c for c in found.both if c.lower() in _LIKELY_KEYS] or found.both[:1]
    return found, keys, tolerance or "0"


def check(
    project: projects.Project,
    first: ResultRef,
    second: ResultRef,
    keys: list[str],
    by_position: bool,
    tolerance: str,
) -> tuple[compare.Comparison, bool | None, str, Speed | None]:
    a, b = _sides(project, first, second)
    same, said = data_said(a, b)
    workspace = project.directory / runs.RUNS
    workspace.mkdir(exist_ok=True)
    result = compare.compare(
        a.file,
        b.file,
        keys=keys,
        by_position=by_position,
        tolerance=tolerance,
        names=(a.title, b.title),
        workspace=workspace,
    )
    return result, same, said, speed(project, a, b) if same else None


def _timing(project: projects.Project, side: _Side) -> Timing:
    run = side.run
    assert run
    read = [d.fingerprint for d in run.data]
    alike = [
        r.seconds
        for r in runs.listing(project, run.program)
        if r.outcome == "finished"
        and r.seconds is not None
        and r.code.fingerprint == run.code.fingerprint
        and r.computer == run.computer
        and [d.fingerprint for d in r.data] == read
    ][:MEASURES]
    return Timing(
        title=run.name,
        runs=len(alike),
        median=median(alike),
        low=min(alike),
        high=max(alike),
    )


def speed(project: projects.Project, a: _Side, b: _Side) -> Speed | None:
    """Only for two programs that really ran on this computer with the same data."""
    if not a.run or not b.run or a.run.program == b.run.program:
        return None
    if a.run.computer != b.run.computer or a.run.seconds is None or b.run.seconds is None:
        return None
    one, two = _timing(project, a), _timing(project, b)
    if min(one.runs, two.runs) < MEASURES:
        said = f"Measure again {MEASURES} times each before saying which is faster."
    elif one.high < two.low or two.high < one.low:
        fast, slow = (one, two) if one.median < two.median else (two, one)
        said = (
            f"{fast.title} was faster than {slow.title} in every one of the last {MEASURES} runs."
        )
    else:
        said = "Their times overlap: neither is clearly faster."
    return Speed(said=said, timings=[one, two])
