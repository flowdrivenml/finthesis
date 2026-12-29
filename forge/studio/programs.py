"""Programs in a project: list, make, run, stop, and read kept runs.

Listing only reads files. Only ``/run`` builds or runs anything, after the
person clicked, and never for an imported project that is not trusted.
"""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field

from forge.datastore.store import Store
from forge.lab import projects
from forge.lab.programs import (
    answers,
    compare,
    data,
    guide,
    manifest,
    runs,
    starters,
    tools,
    worker,
)
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import open_code
from forge.studio.apps import discovery

_LOG = 200_000
_ROWS = 100
_POINTS = 2000


class ProgramData(BaseModel):
    alias: str
    id: str


class ProgramInfo(BaseModel):
    id: str
    name: str
    language: str
    about: str
    folder: str
    data: list[ProgramData]
    build: list[str]
    run: list[str]
    query: str
    # Why finthesis.toml cannot be used.
    problem: str
    last: runs.Outcome | None
    last_number: int | None


class OfferInfo(BaseModel):
    id: str
    language: str
    query: str


class Programs(BaseModel):
    programs: list[ProgramInfo]
    offers: list[OfferInfo]
    # Why nothing may run here yet; empty when it may.
    untrusted: str


class NewCode(BaseModel):
    """What the New code form offers."""

    needs: list[tools.Need]
    data: list[data.DataChoice]


class NewProgram(BaseModel):
    language: manifest.Language
    name: str = Field(max_length=80)
    data: list[str] = Field(default_factory=list[str], max_length=8)
    build: str = Field(default="", max_length=2000)
    run: str = Field(default="", max_length=2000)


class AddProgram(BaseModel):
    folder: str = Field(max_length=500)
    data: list[str] = Field(default_factory=list[str], max_length=8)


class Made(BaseModel):
    id: str


class StartRun(BaseModel):
    program: str = Field(max_length=500)
    # Run even though the disk is nearly full.
    anyway: bool = False
    # More than one, to measure how long it takes.
    times: int = Field(default=1, ge=1, le=answers.MEASURES)


class Started(BaseModel):
    number: int | None = None
    # Said instead of starting, until the person agrees.
    warning: str = ""


class ChosenRun(BaseModel):
    program: str = Field(max_length=500)
    number: int = Field(ge=1)


class RunInfo(BaseModel):
    run: runs.ProgramRun
    # What deleting it would free.
    size: int


class RunLog(BaseModel):
    text: str
    cut: bool


class Table(BaseModel):
    columns: list[str]
    rows: list[list[str | None]]
    total: int
    # Time and value, only when the result is exactly that.
    chart: list[tuple[str, float]] | None = None


class Freed(BaseModel):
    bytes: int


class OpenCode(BaseModel):
    program: str = Field(max_length=500)
    app: str = Field(max_length=40)
    file: str = Field(default="", max_length=500)
    line: int | None = Field(default=None, ge=1, le=10_000_000)
    column: int = Field(default=1, ge=1, le=100_000)


class Two(BaseModel):
    first: answers.ResultRef
    second: answers.ResultRef


class CompareStart(compare.Columns):
    keys: list[str]
    tolerance: str


class CompareRequest(Two):
    keys: list[str] = Field(default=[], max_length=50)
    by_position: bool = False
    tolerance: str = Field(default=compare.DEFAULT_TOLERANCE, max_length=40)


class Compared(BaseModel):
    result: compare.Comparison
    # None when it is not known what one of them read.
    same_data: bool | None
    data: str
    speed: answers.Speed | None


class GuideFile(BaseModel):
    file: str
    action: str
    text: str


class Guide(BaseModel):
    # Files that hold the guide now.
    present: list[str]
    changes: list[GuideFile]
    digest: str
    # Data whose source has rules about sharing it.
    shared_rules: list[str]


class Agreed(BaseModel):
    digest: str = Field(max_length=64)


def _table(file: Path) -> Table:
    import duckdb

    reader = {".parquet": "read_parquet", ".csv": "read_csv_auto", ".json": "read_json_auto"}[
        file.suffix.lower()
    ]
    database = duckdb.connect()
    database.execute("SET TimeZone='UTC'")  # Times are shown as stored.
    name = "'" + str(file).replace("'", "''") + "'"
    database.execute(f"SET allowed_paths=[{name}]")
    database.execute("SET enable_external_access=false")
    try:
        source = f"{reader}({name})"
        described = database.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
        counted = database.execute(f"SELECT count(*) FROM {source}").fetchone()
        assert counted
        total = int(counted[0])
        rows = database.execute(
            f"SELECT COLUMNS(*)::VARCHAR FROM {source} LIMIT {_ROWS}"
        ).fetchall()
        chart = None
        kinds = [str(row[1]) for row in described]
        if len(kinds) == 2 and 1 < total <= _POINTS:
            times = [i for i, k in enumerate(kinds) if k.startswith(("TIMESTAMP", "DATE"))]
            numbers = [
                i
                for i, k in enumerate(kinds)
                if k.startswith(("DOUBLE", "FLOAT", "DECIMAL", "BIGINT", "INTEGER", "HUGEINT"))
            ]
            if len(times) == 1 and len(numbers) == 1:
                pairs: list[Any] = database.execute(
                    f"SELECT COLUMNS(*)::VARCHAR FROM {source}"
                ).fetchall()
                chart = [
                    (row[times[0]], float(row[numbers[0]]))
                    for row in pairs
                    if row[times[0]] is not None and row[numbers[0]] is not None
                ]
    except (duckdb.Error, ValueError) as error:
        raise FinThesisError(f"{file.name} cannot be read as a table: {error}"[:300]) from error
    finally:
        database.close()
    return Table(
        columns=[str(row[0]) for row in described],
        rows=[list(row) for row in rows],
        total=total,
        chart=chart,
    )


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()
    one = "/projects/{project_id}/programs"

    found_apps = discovery.Cache()

    def store() -> Store:
        return Store(context.paths, testing=context.testing)

    def chosen(project_id: UUID) -> projects.Project:
        return projects.resolve(context.paths, str(project_id))

    def datasets(language: str, identities: list[str]) -> dict[str, str]:
        """Each chosen dataset with its short name, refusing what cannot be read."""
        by_id = {item.id: item for item in data.choices(store())}
        named: dict[str, str] = {}
        for identity in identities:
            item = by_id.get(identity)
            if not item:
                raise FinThesisError(f"There is no dataset {identity}.")
            if language != "other" and not getattr(item, language):
                raise FinThesisError(item.why or f"{identity} cannot be read from this language.")
            alias, number = item.alias, 2
            while alias in named:
                alias, number = f"{item.alias}_{number}", number + 1
            named[alias] = identity
        return named

    def noted(project: projects.Project, named: dict[str, str]) -> None:
        for identity in named.values():
            data.note_use(store(), project, identity)

    @api.get("/programs/new")
    def new_code() -> NewCode:
        return NewCode(needs=tools.needs(), data=data.choices(store()))

    @api.get(one)
    def inventory(project_id: UUID) -> Programs:
        project = chosen(project_id)
        found, offers = manifest.discover(project)
        listed: list[ProgramInfo] = []
        for program in found:
            item = program.manifest
            latest = next(iter(runs.listing(project, program.id)), None)
            listed.append(
                ProgramInfo(
                    id=program.id,
                    name=program.name,
                    language=item.language if item else "other",
                    about=item.about if item else "",
                    folder=str(program.folder),
                    data=[ProgramData(alias=a, id=i) for a, i in item.data.items()] if item else [],
                    build=item.build if item else [],
                    run=item.run if item else [],
                    query=item.query if item else "",
                    problem=program.problem,
                    last=latest.outcome if latest else None,
                    last_number=latest.number if latest else None,
                )
            )
        return Programs(
            programs=listed,
            offers=[OfferInfo(id=o.id, language=o.language, query=o.query) for o in offers],
            untrusted=worker.untrusted(project),
        )

    @api.post(one)
    def create(project_id: UUID, body: NewProgram) -> Made:
        project = chosen(project_id)
        named = datasets(body.language, body.data)
        plan = starters.plan(body.language, body.name, named, build=body.build, run=body.run)
        first = next(iter(named.values()), None)
        ordered = first is None or store().load(*data.split(first)).kind == "canonical"
        identity = starters.create(project, plan, ordered=ordered)
        noted(project, named)
        return Made(id=identity)

    @api.post(one + "/add")
    def add(project_id: UUID, body: AddProgram) -> Made:
        project = chosen(project_id)
        offer = next((o for o in manifest.discover(project)[1] if o.id == body.folder), None)
        if not offer:
            raise FinThesisError("That folder is no longer offered.")
        named = datasets(offer.language, body.data)
        starters.adopt(project, offer, named)
        noted(project, named)
        return Made(id=offer.id)

    @api.post(one + "/run")
    def start(project_id: UUID, body: StartRun) -> Started:
        project = chosen(project_id)
        if reason := worker.untrusted(project):
            raise FinThesisError(reason)
        manifest.find(project, body.program)
        if not body.anyway and (warning := worker.low_disk(project)):
            return Started(warning=warning)
        with tempfile.TemporaryFile() as errors:
            child = subprocess.Popen(
                worker.command(context, project, body.program, times=body.times),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                env=worker.process_environment(),
                # Its own session: closing Studio leaves the run going.
                start_new_session=True,
            )
            assert child.stdout
            with child.stdout:
                line = child.stdout.readline()
            threading.Thread(target=child.wait, daemon=True).start()
        said = Started.model_validate_json(line) if line.startswith(b'{"number"') else None
        if said:
            return said
        if line.startswith(b'{"refused"'):
            import json

            raise FinThesisError(str(json.loads(line)["refused"]))
        raise FinThesisError("The run could not be started. Try `ft run` in the program's folder.")

    @api.post(one + "/stop")
    def stop(project_id: UUID, body: ChosenRun) -> None:
        run = runs.load(chosen(project_id), body.program, body.number)
        if run.outcome != "running" or not run.pid:
            return
        try:
            os.kill(run.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    @api.get(one + "/runs")
    def history(project_id: UUID, program: str) -> list[RunInfo]:
        project = chosen(project_id)
        manifest.folder_of(project, program)
        folder = runs.folder(project, program)
        return [
            RunInfo(run=run, size=runs.size(folder / str(run.number)))
            for run in runs.listing(project, program)
        ]

    @api.get(one + "/log")
    def log(project_id: UUID, program: str, number: int) -> RunLog:
        project = chosen(project_id)
        run = runs.load(project, program, number)
        file = runs.folder(project, program) / str(run.number) / runs.LOG
        if file.is_symlink() or not file.is_file():
            return RunLog(text="", cut=False)
        with file.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - _LOG))
            text = stream.read(_LOG).decode("utf-8", errors="replace")
        return RunLog(text=text, cut=size > _LOG)

    @api.get(one + "/result")
    def result(project_id: UUID, program: str, number: int, name: str) -> Table:
        project = chosen(project_id)
        run = runs.load(project, program, number)
        return _table(runs.result_file(project, program, run, name))

    @api.get(one + "/apps")
    def open_with(project_id: UUID, program: str) -> list[open_code.CodeApp]:
        item = manifest.find(chosen(project_id), program).manifest
        assert item
        return open_code.apps(context, found_apps.get(), item.language)

    @api.post(one + "/open")
    def open_program(project_id: UUID, body: OpenCode) -> None:
        project = chosen(project_id)
        # An editor's language help can build and run code as it opens.
        if reason := worker.untrusted(project):
            raise FinThesisError(reason)
        program = manifest.find(project, body.program)
        open_code.open_in(
            context,
            found_apps.get(),
            project,
            program,
            body.app,
            body.file,
            body.line,
            body.column,
        )

    @api.get("/projects/{project_id}/answers")
    def comparable(project_id: UUID) -> list[answers.Listed]:
        return answers.listed(chosen(project_id))

    @api.post("/projects/{project_id}/compare/columns")
    def compare_columns(project_id: UUID, body: Two) -> CompareStart:
        found, keys, tolerance = answers.columns(chosen(project_id), body.first, body.second)
        return CompareStart(**found.model_dump(), keys=keys, tolerance=tolerance)

    @api.post("/projects/{project_id}/compare")
    def compare_answers(project_id: UUID, body: CompareRequest) -> Compared:
        result, same, said, speed = answers.check(
            chosen(project_id),
            body.first,
            body.second,
            body.keys,
            body.by_position,
            body.tolerance,
        )
        return Compared(result=result, same_data=same, data=said, speed=speed)

    @api.get("/projects/{project_id}/guide")
    def read_guide(project_id: UUID) -> Guide:
        project = chosen(project_id)
        changes = guide.plan(project, store())
        return Guide(
            present=guide.present(project),
            changes=[GuideFile(file=c.file, action=c.action, text=c.text) for c in changes],
            digest=guide.digest(changes),
            shared_rules=guide.shared_rules(project, store()),
        )

    @api.post("/projects/{project_id}/guide")
    def add_guide(project_id: UUID, body: Agreed) -> None:
        guide.apply(chosen(project_id), store(), body.digest)

    @api.post("/projects/{project_id}/guide/remove")
    def remove_guide(project_id: UUID) -> None:
        guide.remove(chosen(project_id))

    @api.post(one + "/delete")
    def delete(project_id: UUID, body: ChosenRun) -> Freed:
        return Freed(bytes=runs.delete(chosen(project_id), body.program, body.number))

    return api
