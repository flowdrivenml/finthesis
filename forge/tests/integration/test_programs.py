"""Programs in a project: the starters, running them and what a run keeps.

Nothing leaves this computer, except that the Rust test lets Cargo fetch its
packages; it runs only with FINTHESIS_TEST_CARGO=1.
"""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from forge.cli.main import main
from forge.lab import projects
from forge.lab.programs import manifest, runs, starters, tools, worker
from forge.lab.projects import imported
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import programs as routes

from .programs_data import BARS, add_bars, pq, workspace
from .programs_data import project as new_project


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    return workspace(tmp_path / "checkout")


@pytest.fixture
def bars(context: ApplicationContext) -> Path:
    return add_bars(context)


@pytest.fixture
def project(context: ApplicationContext) -> projects.Project:
    return new_project(context)


def make(project: projects.Project, language: str, name: str, **commands: str) -> str:
    plan = starters.plan(language, name, {"bars": BARS}, **commands)  # type: ignore[arg-type]
    return starters.create(project, plan)


def own(project: projects.Project, name: str, code: str) -> str:
    """A program of one's own: ``main.py`` run by this Python."""
    identity = make(project, "other", name, run=f"{sys.executable} main.py")
    (project.directory / identity / "main.py").write_text(code)
    return identity


def start(
    context: ApplicationContext, project: projects.Project, identity: str
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        worker.command(context, project, identity),
        stdout=subprocess.PIPE,
        env=worker.process_environment(),
    )


def run(context: ApplicationContext, project: projects.Project, identity: str) -> runs.ProgramRun:
    child = start(context, project, identity)
    said = child.communicate(timeout=300)[0]
    line = json.loads(said.splitlines()[0])
    assert "number" in line, line
    return runs.load(project, identity, line["number"])


def refused(context: ApplicationContext, project: projects.Project, identity: str) -> str:
    child = start(context, project, identity)
    said = json.loads(child.communicate(timeout=60)[0].splitlines()[0])
    return said["refused"]


def wait(check: Callable[[], object], seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "did not happen"
        time.sleep(0.05)


def log_of(project: projects.Project, record: runs.ProgramRun) -> str:
    folder = runs.folder(project, record.program) / str(record.number)
    return (folder / runs.LOG).read_text()


def alive(process: int) -> bool:
    try:
        state = Path(f"/proc/{process}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


@pytest.mark.parametrize("language", ["python", "sql"])
def test_starter_works_untouched(
    context: ApplicationContext, bars: Path, project: projects.Project, language: str
) -> None:
    before = bars.read_bytes(), bars.stat().st_mtime_ns
    identity = make(project, language, "first look")
    assert identity == "code/first-look"
    record = run(context, project, identity)
    assert record.outcome == "finished", (record.problem, log_of(project, record))
    assert [r.name for r in record.results] == ["result.parquet"]
    assert record.data[0].id == BARS and record.data[0].rows in (None, 500)
    assert record.data[0].fingerprint.startswith("sha256:")
    assert record.seconds is not None and record.exit_code == 0
    assert record.code.fingerprint.startswith("sha256:")
    assert (bars.read_bytes(), bars.stat().st_mtime_ns) == before

    where = runs.folder(project, identity) / "1"
    for name in ("record.json", "log.txt", "out/result.parquet"):
        assert stat.S_IMODE((where / name).stat().st_mode) == 0o444, name
    assert not (where / "run.json").exists() and not (where / "started.json").exists()
    # No path of this computer's data is kept.
    assert str(bars.parent) not in (where / "record.json").read_text()
    assert (project.directory / ".runs/.gitignore").read_text().endswith("*\n")


def test_a_record_is_never_written_over(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    identity = make(project, "sql", "q")
    first = run(context, project, identity)
    with pytest.raises(FileExistsError):
        runs.write(runs.folder(project, identity) / "1/record.json", first, final=True)
    assert run(context, project, identity).number == 2
    assert runs.delete(project, identity, 2) > 0
    assert run(context, project, identity).number == 3


@pytest.mark.parametrize("language", ["python", "sql"])
def test_the_folder_works_without_finthesis(
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    tmp_path: Path,
    language: str,
) -> None:
    identity = make(project, language, "alone")
    copy = tmp_path / "a folder with spaces" / "alone"
    shutil.copytree(project.directory / identity, copy)
    (copy / "data.json").write_text(
        json.dumps({"data": {"bars": {"files": [str(bars)]}}, "output": "out"})
    )
    script = ["run.py", "query.sql"] if language == "sql" else ["main.py"]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "FINTHESIS_RUN_FILE")}
    done = subprocess.run(
        [sys.executable, "-I", *script], cwd=copy, env=env, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    assert (copy / "out/result.parquet").is_file()


@pytest.mark.skipif(
    not (os.environ.get("FINTHESIS_TEST_CARGO") and tools.cargo()),
    reason="set FINTHESIS_TEST_CARGO=1 to let Cargo build the Rust starter",
)
def test_rust_starter_builds_and_runs(
    context: ApplicationContext, bars: Path, project: projects.Project, tmp_path: Path
) -> None:
    identity = make(project, "rust", "momentum-fast")
    folder = project.directory / identity
    lock = (folder / "Cargo.lock").read_bytes()
    record = run(context, project, identity)
    assert record.outcome == "finished", (record.problem, log_of(project, record))
    assert record.build_seconds and record.seconds is not None
    assert record.results[0].name == "result.parquet"
    assert (folder / "Cargo.lock").read_bytes() == lock
    assert record.tools["cargo"].startswith("cargo ")

    # A mistake is told with its file and line, and the compiler's words.
    source = folder / "src/main.rs"
    good = source.read_text()
    source.write_text(good.replace("Ok(())", "let a = vec![1]; let b = a; drop(a); Ok(())"))
    broken = run(context, project, identity)
    assert broken.outcome == "build_failed" and broken.problem
    assert broken.problem.file == "src/main.rs" and broken.problem.line
    assert broken.problem.detail.startswith("A value was used after it was moved.")
    assert "E0382" in broken.problem.original
    assert broken.seconds is None

    source.write_text(good.replace("Ok(())", 'panic!("boom");'))
    panicked = run(context, project, identity)
    assert panicked.outcome == "failed" and panicked.problem
    assert panicked.problem.detail == "The program panicked."
    assert panicked.problem.file == "src/main.rs"

    # Copied away, it builds and runs with a data file the person wrote.
    source.write_text(good)
    copy = tmp_path / "elsewhere"
    shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("target"))
    (copy / "data.json").write_text(
        json.dumps({"data": {"bars": {"files": [str(bars)]}}, "output": "out"})
    )
    done = subprocess.run([tools.cargo() or "", "run", "--release", "--locked"], cwd=copy)
    assert done.returncode == 0 and (copy / "out/result.parquet").is_file()


def test_names_of_other_scripts_and_no_overwriting(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    identity = make(project, "sql", "Объём по часам")
    assert identity == "code/Объём-по-часам"
    assert run(context, project, identity).outcome == "finished"
    (project.directory / identity / "query.sql").write_text("-- mine\nSELECT 1 AS one")
    with pytest.raises(FinThesisError, match="already there"):
        make(project, "sql", "Объём по часам")
    assert "mine" in (project.directory / identity / "query.sql").read_text()
    long = make(project, "sql", "long " * 16)
    assert len(Path(long).name.encode()) <= 80
    assert run(context, project, long).outcome == "finished"


def test_commands_are_words_and_never_a_shell(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    identity = make(
        project,
        "other",
        "odd",
        run=f"""{sys.executable} -c "import sys; print(sys.argv[1:])" ';' touch '$(touch a)' '&&' '`touch b`'""",
    )
    record = run(context, project, identity)
    assert record.outcome == "no_result"
    assert "[';', 'touch', '$(touch a)', '&&', '`touch b`']" in log_of(project, record)
    assert sorted(p.name for p in (project.directory / identity).iterdir()) == [
        ".gitignore",
        "README.md",
        "finthesis.toml",
    ]


@pytest.mark.parametrize(
    "statement",
    [
        "COPY bars TO '{data}'",
        "COPY (SELECT 1) TO 'stolen.csv'",
        "ATTACH 'other.db'",
        "INSTALL httpfs",
        "SET enable_external_access=true",
    ],
)
def test_sql_only_reads(
    context: ApplicationContext, bars: Path, project: projects.Project, statement: str
) -> None:
    before = bars.read_bytes()
    identity = make(project, "sql", "writes")
    query = project.directory / identity / "query.sql"
    query.write_text(statement.format(data=bars) + ";\nSELECT 1 AS one;\n")
    record = run(context, project, identity)
    assert record.outcome == "failed" and record.problem
    assert record.problem.file == "query.sql" and record.problem.line == 1
    assert bars.read_bytes() == before and not (query.parent / "stolen.csv").exists()


def test_sql_cannot_read_other_files_and_says_the_line(
    context: ApplicationContext, bars: Path, project: projects.Project, tmp_path: Path
) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("only mine")
    identity = make(project, "sql", "peek")
    query = project.directory / identity / "query.sql"
    query.write_text(f"-- look around\n\nSELECT *\nFROM read_text('{secret}');\n")
    record = run(context, project, identity)
    assert record.outcome == "failed" and "only mine" not in log_of(project, record)
    query.write_text("SELECT 1 AS a;\n\n-- then\nSELECT\n  nope\nFROM bars;\n")
    record = run(context, project, identity)
    assert record.problem and record.problem.line == 5, record.problem


def test_stop_ends_everything_it_started(
    context: ApplicationContext, bars: Path, project: projects.Project, tmp_path: Path
) -> None:
    note = tmp_path / "children"
    identity = own(
        project,
        "slow",
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'],\n"
        "                         start_new_session=True)\n"
        f"open({str(note)!r}, 'w').write(str(child.pid))\n"
        "print('working', flush=True)\n"
        "time.sleep(600)\n",
    )
    child = start(context, project, identity)
    wait(note.exists)
    wait(lambda: note.read_text())
    started = int(note.read_text())
    # A second start of the same program is refused while this one goes on.
    assert "already running" in refused(context, project, identity)
    current = runs.load(project, identity, 1)
    assert current.outcome == "running" and current.pid
    with pytest.raises(FinThesisError, match="Stop the run"):
        runs.delete(project, identity, 1)
    os.kill(current.pid, signal.SIGTERM)
    child.communicate(timeout=30)
    record = runs.load(project, identity, 1)
    assert record.outcome == "stopped" and "working" in log_of(project, record)
    wait(lambda: not alive(started))


def test_only_a_few_run_at_once(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    names = [own(project, f"wait {i}", "import time; time.sleep(600)") for i in range(4)]
    going = [start(context, project, name) for name in names[: runs.AT_ONCE]]
    for child in going:
        assert child.stdout and b"number" in child.stdout.readline()
    assert "Wait for one" in refused(context, project, names[-1])
    assert runs.listing(project, names[-1]) == []
    for child in going:
        child.terminate()
        child.communicate(timeout=30)


def test_a_run_whose_process_vanished_is_interrupted(
    context: ApplicationContext, bars: Path, project: projects.Project, tmp_path: Path
) -> None:
    note = tmp_path / "pid"
    identity = own(
        project,
        "gone",
        f"import os, time; open({str(note)!r}, 'w').write(str(os.getpid())); time.sleep(600)",
    )
    child = start(context, project, identity)
    wait(lambda: note.exists() and note.read_text())
    child.kill()
    child.communicate()
    record = runs.load(project, identity, 1)
    os.kill(int(note.read_text()), signal.SIGKILL)
    assert record.outcome == "interrupted"
    assert runs.listing(project, identity)[0].outcome == "interrupted"


def test_a_crash_and_an_endless_output(
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = own(project, "crash", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
    record = run(context, project, identity)
    assert record.outcome == "failed" and record.problem
    assert "signal 9" in record.problem.detail

    identity = own(project, "memory", "x = bytearray(10**18)")
    record = run(context, project, identity)
    assert record.problem and "more memory" in record.problem.detail

    monkeypatch.setattr(worker, "LOG_HEAD", 1000)
    monkeypatch.setattr(worker, "LOG_TAIL", 100)
    log = worker.Log(context.paths.root / "log", None)
    for i in range(10_000):
        log.write(f"line {i}\n".encode())
    text = log.close()
    assert text.startswith("line 0\n") and text.endswith("line 9999\n")
    assert "left out" in text and len(text) < 1300


def test_a_kept_run_holds_no_keys_and_no_data(
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BROKER_API_KEY", "invented-value-123456")
    identity = own(
        project,
        "keys",
        "import os\n"
        "print('seen', os.environ.get('BROKER_API_KEY'))\n"
        "print('token=abcdefghijklmnop123456')\n",
    )
    folder = project.directory / identity
    (folder / ".env").write_text("A=1")
    (folder / "server.pem").write_text("x")
    (folder / "copy.csv").write_text("a,b\n1,2\n")
    (folder / "config.py").write_text('API_KEY = "sk-invented0000000000000000"\n')
    (folder / "data.json").write_text("{}")
    (folder / "outside").symlink_to(context.paths.root)
    record = run(context, project, identity)
    where = runs.folder(project, identity) / str(record.number)
    kept = sorted(p.relative_to(where / "source").as_posix() for p in (where / "source").rglob("*"))
    # main.py prints a token, so its copy is left out too.
    assert kept == [".gitignore", "README.md", "finthesis.toml"]
    assert any("config.py" in name for name in record.code.left_out)
    log = log_of(project, record)
    assert "seen None" in log and "abcdefghijklmnop" not in log and "[key left out]" in log
    everything = "".join(
        p.read_text(errors="ignore") for p in where.rglob("*") if p.is_file() and not p.is_symlink()
    )
    assert "sk-invented" not in everything and "invented-value" not in everything


def test_links_that_point_outside(
    context: ApplicationContext, bars: Path, project: projects.Project, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / manifest.FILE).write_text(
        'version = 1\nname = "x"\nlanguage = "other"\nrun = ["id"]\n'
    )
    (project.directory / "code").mkdir()
    (project.directory / "code/linked").symlink_to(outside)
    assert manifest.discover(project)[0] == []
    with pytest.raises(FinThesisError):
        manifest.find(project, "code/linked")
    for identity in ("../x", "code/../..", "/etc", ".runs"):
        with pytest.raises(FinThesisError):
            manifest.folder_of(project, identity)

    # A result that is a link to the data is not kept as a result.
    identity = own(
        project,
        "linker",
        "import json, os\n"
        "run = json.load(open(os.environ['FINTHESIS_RUN_FILE']))\n"
        "os.symlink(run['data']['bars']['files'][0], run['output'] + '/result.parquet')\n",
    )
    assert run(context, project, identity).outcome == "no_result"


def test_the_contract_and_a_data_that_is_gone(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    identity = make(project, "sql", "q")
    file = project.directory / identity / manifest.FILE
    good = file.read_text()
    for new, word in (
        ("version = 2", "version"),
        ('version = 1\nbuild = ["x"]', "SQL program"),
        ('version = 1\nextra = "1"', "extra"),
    ):
        file.write_text(good.replace("version = 1", new))
        with pytest.raises(FinThesisError, match=word):
            manifest.find(project, identity)
        assert manifest.discover(project)[0][0].problem
    file.write_text(good)
    bars.write_bytes(b"changed")
    assert "changed" in refused(context, project, identity)
    assert runs.listing(project, identity) == []


def imported_project(context: ApplicationContext) -> tuple[projects.Project, Path]:
    project = new_project(context, "from-elsewhere")
    mark = project.directory / "ran"
    folder = project.directory / "source" / "tool"
    folder.mkdir(parents=True)
    (folder / manifest.FILE).write_text(
        "version = 1\nname = 'tool'\nlanguage = 'other'\n"
        f"build = ['touch', '{mark}']\nrun = ['touch', '{mark}']\n"
    )
    (project.directory / imported.RECORD).write_text(
        imported.ImportRecord(kind="link", source="https://example.org/x").model_dump_json()
    )
    return project, mark


def test_an_untrusted_project_builds_and_runs_nothing(
    context: ApplicationContext, bars: Path
) -> None:
    project, mark = imported_project(context)
    assert [p.id for p in manifest.discover(project)[0]] == ["source/tool"]
    assert "say you trust it" in refused(context, project, "source/tool")
    assert not mark.exists() and not (project.directory / ".runs").exists()
    # A record that cannot be read does not mean the project is one's own.
    (project.directory / imported.RECORD).write_text("{")
    assert "cannot be read" in refused(context, project, "source/tool")
    assert not mark.exists()


@pytest_asyncio.fixture
async def client(context: ApplicationContext) -> AsyncGenerator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(routes.router(context))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as value:
        yield value


@pytest.mark.asyncio
async def test_the_button_and_ft_run_keep_the_same_record(
    client: httpx.AsyncClient,
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    offered = (await client.get("/programs/new")).json()
    assert [d["id"] for d in offered["data"]] == [BARS] and offered["data"][0]["rust"]
    made = await client.post(
        f"/projects/{project.id}/programs",
        json={"language": "sql", "name": "by hand", "data": [BARS]},
    )
    assert made.json() == {"id": "code/by-hand"}, made.text
    # Looking at the page runs nothing.
    listed = (await client.get(f"/projects/{project.id}/programs")).json()
    assert listed["programs"][0]["last"] is None and not (project.directory / ".runs").exists()

    body = {"program": "code/by-hand"}
    started = (await client.post(f"/projects/{project.id}/programs/run", json=body)).json()
    assert started == {"number": 1, "warning": ""}
    wait(lambda: runs.load(project, "code/by-hand", 1).outcome != "running")

    monkeypatch.chdir(project.directory / "code/by-hand")
    where = ["--project-root", str(context.paths.root)]
    capfd.readouterr()
    assert main([*where, "run", "--testing", "--json"]) == 0
    second = json.loads(capfd.readouterr().out)
    monkeypatch.chdir(context.paths.root)
    assert main([*where, "run", "--testing", "by hand"]) == 0

    history = (await client.get(f"/projects/{project.id}/programs/runs", params=body)).json()
    assert [h["run"]["number"] for h in history] == [3, 2, 1] and history[0]["size"] > 0
    first = history[2]["run"]
    for key in ("program", "name", "outcome", "build", "run", "data", "tools", "computer"):
        assert first[key] == second[key], key
    assert first["code"] == second["code"]

    query = {"program": "code/by-hand", "number": 1}
    table = (
        await client.get(
            f"/projects/{project.id}/programs/result", params={**query, "name": "result.parquet"}
        )
    ).json()
    assert table["total"] == 100 and table["columns"][1] == "event_time"
    log = (await client.get(f"/projects/{project.id}/programs/log", params=query)).json()
    assert "100 rows written" in log["text"]
    freed = await client.post(f"/projects/{project.id}/programs/delete", json=query)
    assert freed.json()["bytes"] > 0 and not (runs.folder(project, "code/by-hand") / "1").exists()

    monkeypatch.setattr(worker, "LOW_DISK", 10**18)
    warned = (await client.post(f"/projects/{project.id}/programs/run", json=body)).json()
    assert warned["number"] is None and "nearly full" in warned["warning"]


def test_sql_reads_times_as_utc(
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    identity = make(project, "sql", "hours")
    (project.directory / identity / "query.sql").write_text(
        "SELECT min(hour(event_time)) AS first FROM bars;\n"
    )
    record = run(context, project, identity)
    assert record.outcome == "finished", record.problem
    result = runs.result_file(project, identity, record, "result.parquet")
    assert pq.read_table(result).column("first").to_pylist() == [0]
