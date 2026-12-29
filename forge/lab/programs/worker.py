"""One run, in a process of its own: ``python -m forge.lab.programs.worker``.

Studio's Run button and ``ft run`` both start this, so both keep the same record.
It goes on when the page or Studio closes. SIGTERM or Ctrl-C stops it, together
with everything it started. It prints one JSON line when the run has begun or was
refused; with ``--echo`` the program's output follows.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, cast

from forge.datastore.store import Store
from forge.lab import environments, projects
from forge.lab.projects import imported
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext, build_context

from . import data, errors, manifest, runs, snapshot, tools

LOG_HEAD = 4 * 1024**2
LOG_TAIL = 1024**2
LOW_DISK = 2 * 1024**3
_SECRET_VARIABLE = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.I)
_TIME = "/usr/bin/time"


def untrusted(project: projects.Project) -> str:
    """Why nothing of this project may run yet; empty when it may."""
    item = imported.record(project)
    if (project.directory / imported.RECORD).exists() and not item:
        return "This project's import record cannot be read, so nothing runs."
    if item and not item.trusted:
        return (
            "This project came from elsewhere. Open Project files, install it and say you "
            "trust it. Then its programs can run."
        )
    return ""


def low_disk(project: projects.Project) -> str:
    free = shutil.disk_usage(project.directory).free
    if free >= LOW_DISK:
        return ""
    return f"The disk is nearly full: {free / 1024**3:.1f} GB is free."


class Log:
    """Keeps the start and the end of the output, within a largest size."""

    def __init__(self, file: Path, echo: IO[bytes] | None) -> None:
        self.file = file
        self.stream = file.open("wb")
        self.echo = echo
        self.written = 0
        self.dropped = 0
        self.tail: deque[bytes] = deque()
        self.held = 0

    def write(self, chunk: bytes) -> None:
        if self.echo:
            try:
                self.echo.write(chunk)
                self.echo.flush()
            except OSError:
                self.echo = None
        head = chunk[: max(0, LOG_HEAD - self.written)]
        if head:
            self.written += len(head)
            # A full disk must not lose the run's record.
            with suppress(OSError):
                self.stream.write(head)
                self.stream.flush()
        rest = chunk[len(head) :]
        if rest:
            self.tail.append(rest)
            self.held += len(rest)
            while self.held > LOG_TAIL:
                first = self.tail.popleft()
                cut = min(len(first), self.held - LOG_TAIL)
                if cut < len(first):
                    self.tail.appendleft(first[cut:])
                self.held -= cut
                self.dropped += cut

    def close(self) -> str:
        """Finish the file, take out what looks like a key, and return the text."""
        with suppress(OSError):
            if self.dropped:
                self.stream.write(
                    f"\n\n[... {self.dropped:,} bytes of output are left out here ...]\n\n".encode()
                )
            self.stream.writelines(self.tail)
            self.stream.close()
        text = self.file.read_bytes().decode("utf-8", errors="replace")
        clean = snapshot.SECRET_TEXT.sub("[key left out]", text)
        if clean != text:
            self.file.write_text(clean, encoding="utf-8")
        return clean


def _processes() -> dict[int, int]:
    parents: dict[int, int] = {}
    for entry in os.listdir("/proc"):
        if entry.isdecimal():
            with suppress(OSError, IndexError, ValueError):
                text = Path("/proc", entry, "stat").read_text()
                state, parent = text.rsplit(")", 1)[1].split()[:2]
                if state != "Z":
                    parents[int(entry)] = int(parent)
    return parents


def _descendants() -> list[int]:
    parents = _processes()
    found = [os.getpid()]
    for process in found:
        found += [child for child, parent in parents.items() if parent == process]
    return found[1:]


def _signal_all(number: int) -> None:
    for process in _descendants():
        with suppress(ProcessLookupError, PermissionError):
            os.kill(process, number)


def end_all() -> None:
    """Stop everything this run started, also what tried to leave it."""
    if not _descendants():
        return
    _signal_all(signal.SIGTERM)
    deadline = time.monotonic() + 3
    while _descendants() and time.monotonic() < deadline:
        time.sleep(0.05)
    for _ in range(50):
        if not _descendants():
            break
        _signal_all(signal.SIGKILL)
        time.sleep(0.05)


def _adopt_orphans() -> None:
    # PR_SET_CHILD_SUBREAPER: what a program leaves behind stays our descendant.
    with suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)


class Stop:
    asked = False

    def __call__(self, *_: object) -> None:
        self.asked = True


class Step:
    """One command: how it ended, how long it took and how much memory it used."""

    def __init__(self) -> None:
        self.exit_code = 0
        self.signal: int | None = None
        self.seconds = 0.0
        self.memory: int | None = None
        self.diagnostics: list[errors.Diagnostic] = []


def _cargo_line(line: bytes, step: Step, log: Log) -> None:
    try:
        message = json.loads(line)
        reason = message["reason"]
    except (ValueError, KeyError, TypeError):
        log.write(line + b"\n")
        return
    if reason != "compiler-message":
        return
    inner = message["message"]
    rendered = inner.get("rendered") or inner.get("message", "")
    log.write(rendered.encode())
    if inner.get("level") != "error" or not inner.get("spans"):
        return
    span = next((s for s in inner["spans"] if s.get("is_primary")), inner["spans"][0])
    step.diagnostics.append(
        errors.Diagnostic(
            message=inner.get("message", ""),
            code=str(cast("dict[str, object]", inner.get("code") or {}).get("code", "")),
            file=span.get("file_name", ""),
            line=span.get("line_start"),
            column=span.get("column_start"),
            rendered=rendered,
        )
    )


def execute_step(
    command: list[str],
    folder: Path,
    env: dict[str, str],
    log: Log,
    stop: Stop,
    where: Path,
    *,
    cargo: bool = False,
) -> Step:
    """Run a list of words, never through a shell, and collect its output."""
    step = Step()
    measured = where / "memory.tmp"
    timed = os.access(_TIME, os.X_OK)
    wrapped = [_TIME, "-f", "%M", "-o", str(measured), "--", *command] if timed else command
    began = time.monotonic()
    try:
        child = subprocess.Popen(
            wrapped,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if cargo else subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        log.write(f"{command[0]} could not be started: {error.strerror}.\n".encode())
        step.exit_code = 127
        return step
    assert child.stdout
    pipes = [child.stdout, *([child.stderr] if child.stderr else [])]
    pending = b""
    ended: float | None = None
    while pipes:
        ready, _, _ = select.select(pipes, [], [], 0.1)
        for pipe in ready:
            chunk = os.read(pipe.fileno(), 65536)
            if not chunk:
                pipes.remove(pipe)
            elif cargo and pipe is child.stdout:
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    _cargo_line(line, step, log)
                if len(pending) > LOG_HEAD:
                    log.write(pending)
                    pending = b""
            else:
                log.write(chunk)
        if stop.asked:
            end_all()
        elif child.poll() is not None:
            ended = ended or time.monotonic()
            # Something it started still holds the output open.
            if pipes and time.monotonic() - ended > 0.5:
                end_all()
    if pending:
        _cargo_line(pending, step, log)
    while child.poll() is None:
        if stop.asked:
            end_all()
        time.sleep(0.05)
    step.seconds = round(time.monotonic() - began, 3)
    end_all()
    step.exit_code = child.returncode
    if child.returncode < 0:
        step.signal = -child.returncode
    if timed:
        with suppress(OSError, ValueError, IndexError):
            said = measured.read_text().splitlines()
            step.memory = int(said[-1]) * 1024
            if found := re.match(r"Command terminated by signal (\d+)", said[0]):
                step.signal = int(found[1])
                step.exit_code = 128 + step.signal
        measured.unlink(missing_ok=True)
    return step


def environment() -> dict[str, str]:
    """The person's environment, without Studio's own Python and without keys."""
    env = {name: value for name, value in os.environ.items() if not _SECRET_VARIABLE.search(name)}
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(name, None)
    if sys.prefix != sys.base_prefix:
        own = str(Path(sys.executable).parent)
        parts = env.get("PATH", os.defpath).split(os.pathsep)
        env["PATH"] = os.pathsep.join(p for p in parts if p != own)
    # A project's rust-toolchain file must not install a toolchain unasked.
    env["RUSTUP_AUTO_INSTALL"] = "0"
    return env


def _version(command: list[str], folder: Path, env: dict[str, str]) -> str:
    with suppress(OSError, subprocess.TimeoutExpired):
        done = subprocess.run(
            command, cwd=folder, env=env, capture_output=True, text=True, timeout=30
        )
        if done.returncode == 0:
            return done.stdout.strip().splitlines()[0]
    return ""


def computer() -> dict[str, str]:
    cpu = ""
    with suppress(OSError):
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return {
        "system": f"{platform.system()} {platform.release()}",
        "cpu": cpu,
        "cores": str(os.cpu_count()),
        "memory": f"{memory / 1024**3:.0f} GB",
    }


def _commands(
    paths: ProjectPaths, project: projects.Project, program: manifest.Program, env: dict[str, str]
) -> tuple[list[str], list[str], dict[str, str]]:
    """The build and run words for this computer, and the tools' versions."""
    item = program.manifest
    assert item
    build, run = list(item.build), list(item.run)
    versions: dict[str, str] = {}
    if item.language == "rust":
        cargo = tools.cargo()
        if not cargo:
            raise FinThesisError("Cargo is not on this computer. See the steps under New code.")
        env["PATH"] = os.pathsep.join([env.get("PATH", os.defpath), str(Path(cargo).parent)])
        env["CARGO_TARGET_DIR"] = str(program.folder / "target")
        for tool in ("cargo", "rustc"):
            versions[tool] = _version([tool, "--version"], program.folder, env)
    elif item.language == "python":
        python = str(environments.interpreter(paths, environments.selected(project)))
        run = [python if word == "python" and i == 0 else word for i, word in enumerate(run)]
        versions["python"] = _version([python, "--version"], program.folder, env)
    elif item.language == "sql":
        import duckdb

        query = program.folder / item.query
        if query.is_symlink() or not query.is_file():
            raise FinThesisError(f"{item.query} is not there.")
        # Studio's own copy of the runner: the folder's run.py is for use without it.
        runner = Path(__file__).with_name("sql_runner.py")
        run = [sys.executable, "-I", str(runner), item.query]
        versions = {"duckdb": duckdb.__version__, "python": platform.python_version()}
    for command in (build, run):
        # A path is inside the program's folder and may only exist after the build.
        if command and "/" not in command[0] and not shutil.which(command[0], path=env["PATH"]):
            raise FinThesisError(f"{command[0]} is not on this computer.")
    return build, run, versions


def _shown(command: list[str]) -> list[str]:
    """A command as it is kept, without this computer's own paths."""
    return [
        Path(word).name
        if os.path.isabs(word) and (i == 0 or word.endswith("sql_runner.py"))
        else word
        for i, word in enumerate(command)
    ]


def _results(out: Path) -> list[runs.ResultFile]:
    found: list[runs.ResultFile] = []
    for path in sorted(out.iterdir()):
        if path.suffix.lower() not in (".parquet", ".csv", ".json") or path.name.startswith("."):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        found.append(runs.ResultFile(name=path.name, bytes=path.stat().st_size, sha256=digest))
        path.chmod(0o444)
    return found


def _stats(files: list[Path]) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for file in files:
        info = file.stat()
        found.append((info.st_size, info.st_mtime_ns))
    return found


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def execute(
    paths: ProjectPaths,
    testing: bool,
    project: projects.Project,
    identity: str,
    *,
    echo: IO[bytes] | None = None,
    began: Callable[[int], None] = lambda _: None,
    stop: Stop | None = None,
) -> runs.ProgramRun:
    """Check, run and keep. Raises before a run exists when it may not start."""
    if reason := untrusted(project):
        raise FinThesisError(reason)
    program = manifest.find(project, identity)
    item = program.manifest
    assert item
    store = Store(paths, testing=testing)
    found = [data.find(store, alias, name, item.language) for alias, name in item.data.items()]
    env = environment()
    build, run, versions = _commands(paths, project, program, env)

    target = runs.prepare(project, identity)
    lock = None
    for _ in range(20):  # A list of runs looks at the lock for a moment.
        if (lock := runs.try_lock(target / "lock")) is not None:
            break
        time.sleep(0.05)
    if lock is None:
        raise FinThesisError(f"{item.name} is already running.")
    slots = runs.folder(project, identity).parent.parent.parent / ".run-slots"
    slots.mkdir(exist_ok=True)
    slot = next(
        (h for n in range(runs.AT_ONCE) if (h := runs.try_lock(slots / str(n))) is not None), None
    )
    if slot is None:
        os.close(lock)
        raise FinThesisError(f"{runs.AT_ONCE} programs are running. Wait for one to end.")

    stop = stop or Stop()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    _adopt_orphans()

    number = runs.next_number(target)
    where = target / str(number)
    out = where / runs.RESULTS
    out.mkdir(parents=True)
    record = runs.ProgramRun(
        number=number,
        program=identity,
        name=item.name,
        language=item.language,
        outcome="running",
        phase="building" if build else "running",
        started=_now(),
        build=_shown(build),
        run=_shown(run),
        data=[f.record for f in found],
        tools=versions,
        computer=computer(),
        pid=os.getpid(),
    )
    if warning := low_disk(project):
        record.warnings.append(warning)
    runs.write(where / runs.STARTED, record)
    log = Log(where / runs.LOG, echo)
    began(number)
    run_file = where / "run.json"
    try:
        record.code = snapshot.take(program.folder, where)
        run_file.write_text(
            json.dumps(
                {
                    "version": 1,
                    "data": {
                        f.record.alias: {"files": [str(p) for p in f.files], "format": f.format}
                        for f in found
                    },
                    "output": str(out),
                },
                indent=2,
            )
        )
        env["FINTHESIS_RUN_FILE"] = str(run_file)
        before = [_stats(f.files) for f in found]
        built = True
        step = Step()
        if build and not stop.asked:
            words = list(build)
            parse = Path(words[0]).name == "cargo" and "build" in words
            if parse and not any(w.startswith("--message-format") for w in words):
                end = words.index("--") if "--" in words else len(words)
                words.insert(end, "--message-format=json")
            step = execute_step(words, program.folder, env, log, stop, where, cargo=parse)
            record.build_seconds, record.exit_code = step.seconds, step.exit_code
            built = step.exit_code == 0
            if not built:
                record.outcome = "build_failed"
        if built and not stop.asked:
            record.phase = "running"
            runs.write(where / runs.STARTED, record)
            step = execute_step(run, program.folder, env, log, stop, where)
            record.seconds, record.exit_code = step.seconds, step.exit_code
            record.peak_memory = step.memory
        record.results = _results(out)
        if stop.asked:
            record.outcome = "stopped"
        elif built:
            record.outcome = "finished" if record.exit_code == 0 else "failed"
            if record.outcome == "finished" and not record.results:
                record.outcome = "no_result"
        for f, stats in zip(found, before, strict=True):
            if _stats(f.files) != stats:
                record.warnings.append(
                    f"A file of {f.record.id} changed while this ran. Check it with "
                    f"`ft data check {data.split(f.record.id)[0]} --full`."
                )
        text = log.close()
        if record.outcome == "build_failed":
            record.problem = errors.build(step.diagnostics, text)
        elif record.outcome == "failed":
            record.problem = errors.run(
                program.folder, item.language, step.exit_code, step.signal, text
            )
        elif record.outcome == "no_result":
            record.problem = runs.RunProblem(
                title="It wrote no result",
                detail=(
                    "The program ended well, but left no Parquet, CSV or JSON file in the "
                    "result folder named in FINTHESIS_RUN_FILE."
                ),
            )
    except Exception as error:
        end_all()
        log.close()
        record.outcome = "failed"
        record.problem = runs.RunProblem(
            title="The run could not be finished",
            detail="The disk is full."
            if isinstance(error, OSError) and error.errno == 28
            else str(error)[:500],
        )
    finally:
        run_file.unlink(missing_ok=True)
        shutil.rmtree(out / ".spill", ignore_errors=True)
    record.phase, record.pid, record.finished = "", None, _now()
    with suppress(OSError):
        (where / runs.LOG).chmod(0o444)
    runs.write(where / runs.RECORD, record, final=True)
    (where / runs.STARTED).unlink(missing_ok=True)
    os.close(slot)
    os.close(lock)
    return record


def command(
    context: ApplicationContext,
    project: projects.Project,
    identity: str,
    *,
    echo: bool = False,
    times: int = 1,
) -> list[str]:
    """The words that start a run of this program."""
    words = [sys.executable, "-m", "forge.lab.programs.worker"]
    words += ["--root", str(context.paths.root), "--project", project.id]
    words += ["--program", identity]
    if context.settings_file:
        words += ["--config", str(context.settings_file)]
    if context.testing:
        words.append("--testing")
    if echo:
        words.append("--echo")
    if times > 1:
        words += ["--times", str(times)]
    return words


def process_environment() -> dict[str, str]:
    """What the worker needs to import FinThesis, from wherever it is started."""
    root = str(Path(__file__).resolve().parents[3])
    before = os.environ.get("PYTHONPATH", "")
    return {**os.environ, "PYTHONPATH": root + (os.pathsep + before if before else "")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--testing", action="store_true")
    parser.add_argument("--project", required=True)
    parser.add_argument("--program", required=True)
    parser.add_argument("--echo", action="store_true")
    # To measure: this many runs, one after another, each kept.
    parser.add_argument("--times", type=int, default=1, choices=range(1, 11))
    args = parser.parse_args(argv)

    def say(message: dict[str, object]) -> None:
        with suppress(OSError):
            sys.stdout.write(json.dumps(message) + "\n")
            sys.stdout.flush()
            if not args.echo:
                # Studio reads one line and lets go of the pipe.
                null = os.open(os.devnull, os.O_WRONLY)
                os.dup2(null, sys.stdout.fileno())

    try:
        context = build_context(
            project_root=args.root, config_file=args.config, testing=args.testing
        )
        paths = context.paths
        project = projects.resolve(paths, args.project)
        stop = Stop()
        said = False

        def began(number: int) -> None:
            nonlocal said
            if not said or args.echo:
                say({"number": number})
            said = True

        outcome = ""
        for _ in range(args.times):
            outcome = execute(
                paths,
                args.testing,
                project,
                args.program,
                echo=sys.stdout.buffer if args.echo else None,
                began=began,
                stop=stop,
            ).outcome
            if outcome != "finished" or stop.asked:
                break
    except (FinThesisError, OSError) as error:
        say({"refused": str(error)})
        return 2
    return 0 if outcome == "finished" else 1


if __name__ == "__main__":
    raise SystemExit(main())
