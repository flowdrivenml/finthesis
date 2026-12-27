"""Get data through ``finthesis-adapters``, a separate program beside FinThesis.

It downloads into ``data_root/adapters``; its dataset folders are then added to
the new registry, which points at those files. Nothing starts without a review
of the size and dates.
"""

import json
import os
import subprocess
import threading
from datetime import date
from pathlib import Path
from typing import Literal, cast

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.datastore.store import Store
from forge.shared.database.connection import database_environment
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

PROGRAM = "finthesis-adapters"
BUILD = "cargo build --release --manifest-path ../finthesis-adapters/Cargo.toml"

type Market = Literal["spot", "um"]
type Interval = Literal[
    "1s", "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d"
]


class Bars(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market: Market
    symbol: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_]{1,29}$")
    interval: Interval = "1m"
    start: date
    end: date


class Download(Bars):
    reviewed_bytes: int = Field(ge=0)


class AdapterProgram(BaseModel):
    ready: bool
    build: str


class AdapterPlan(BaseModel):
    name: str
    files: int
    bytes: int
    first: str | None
    last: str | None
    missing: list[str]


class AdapterJob(BaseModel):
    state: Literal["idle", "running", "done", "failed", "stopped"] = "idle"
    name: str = ""
    step: str = ""
    done: int = 0
    total: int = 0
    message: str = ""


def program(context: ApplicationContext) -> Path | None:
    named = os.environ.get("FINTHESIS_ADAPTERS")
    path = (
        Path(named)
        if named
        else context.paths.root.parent / PROGRAM / "target" / "release" / PROGRAM
    )
    return path if path.is_file() and os.access(path, os.X_OK) else None


def _arguments(body: Bars) -> list[str]:
    return [
        "--source=binance",
        f"--market={body.market}",
        f"--symbol={body.symbol}",
        "--data=bars",
        f"--interval={body.interval}",
        f"--start={body.start.isoformat()}",
        f"--end={body.end.isoformat()}",
    ]


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line and not line.startswith("progress ")]
    return " ".join(lines[-4:])[-400:] or "The adapter stopped without saying why."


class Downloads:
    """At most one download at a time, which the reader can stop."""

    def __init__(self, context: ApplicationContext) -> None:
        self.context = context
        self.job = AdapterJob()
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False

    def _program(self) -> Path:
        found = program(self.context)
        if not found:
            raise FinThesisError(f"Build the adapters first: {BUILD}")
        return found

    def plan(self, body: Bars) -> AdapterPlan:
        try:
            result = subprocess.run(
                [self._program(), "find", *_arguments(body)],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise FinThesisError("The source took too long to answer.") from None
        if result.returncode:
            raise FinThesisError(_last_line(result.stderr))
        answer = json.loads(result.stdout)
        found = answer["found"]
        days = [str(item["key"]) for item in found["items"]]
        return AdapterPlan(
            name=str(answer["name"]),
            files=len(days),
            bytes=int(found["bytes"]),
            first=min(days, default=None),
            last=max(days, default=None),
            missing=cast(list[str], found["missing"]),
        )

    def start(self, body: Download) -> AdapterJob:
        with self._lock:
            if self.job.state == "running":
                raise FinThesisError("A download is already running.")
            plan = self.plan(body)
            if not plan.files:
                raise FinThesisError("The source has no files for these dates.")
            if plan.bytes > body.reviewed_bytes:
                raise FinThesisError("The download grew since your review. Review it again.")
            self.job = AdapterJob(
                state="running", name=plan.name, step="Downloading", total=plan.files
            )
            self._stopped = False
            self._thread = threading.Thread(target=self._run, args=(body,), daemon=True)
            self._thread.start()
            return self.job.model_copy()

    def _step(self, label: str, arguments: list[str]) -> dict[str, object]:
        with self._lock:
            if self._stopped:
                raise FinThesisError("Stopped.")
            self.job = self.job.model_copy(update={"step": label, "done": 0})
            self._process = process = subprocess.Popen(
                [self._program(), *arguments],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        assert process.stderr and process.stdout
        errors: list[str] = []
        for line in process.stderr:
            words = line.split()
            if words[:1] == ["progress"] and len(words) == 3:
                done, total = words[2].split("/")
                self.job = self.job.model_copy(update={"done": int(done), "total": int(total)})
            else:
                errors = [*errors[-20:], line]
        output = process.stdout.read()
        if process.wait():
            raise FinThesisError(_last_line("".join(errors)))
        return cast(dict[str, object], json.loads(output))

    def _run(self, body: Download) -> None:
        try:
            folder = "adapters-testing" if self.context.testing else "adapters"
            out = self.context.paths.data_root / folder
            # The reader saw the size and said yes.
            raw = str(
                self._step("Downloading", ["fetch", *_arguments(body), f"--out={out}", "--yes"])[
                    "folder"
                ]
            )
            made = str(self._step("Converting", ["convert", raw, f"--out={out}"])["folder"])
            self._step("Checking", ["check", made])
            self.job = self.job.model_copy(update={"step": "Adding to My data"})
            # A thread does not inherit which registry Studio was opened on.
            with database_environment(testing=self.context.testing):
                store = Store(self.context.paths)
                store.add(Path(raw))
                store.add(Path(made))
            self.job = self.job.model_copy(update={"state": "done", "step": ""})
        except Exception as error:  # Whatever happens, the page must hear of it.
            state = "stopped" if self._stopped else "failed"
            message = "" if self._stopped else str(error)[:400]
            self.job = self.job.model_copy(update={"state": state, "message": message})

    def stop(self) -> AdapterJob:
        """Stops only the program this object started."""
        with self._lock:
            if self.job.state == "running":
                self._stopped = True
                if self._process and self._process.poll() is None:
                    self._process.terminate()
        return self.job.model_copy()

    def shutdown(self) -> None:
        self.stop()
        if self._thread:
            self._thread.join(timeout=10)


def router(downloads: Downloads) -> APIRouter:
    api = APIRouter(prefix="/adapters")

    @api.get("/program")
    def state() -> AdapterProgram:
        return AdapterProgram(ready=program(downloads.context) is not None, build=BUILD)

    @api.post("/bars/plan")
    def plan(body: Bars) -> AdapterPlan:
        try:
            return downloads.plan(body)
        except (FinThesisError, OSError, ValueError, KeyError) as error:
            raise HTTPException(409, str(error)) from None

    @api.post("/bars/download")
    def download(body: Download) -> AdapterJob:
        try:
            return downloads.start(body)
        except (FinThesisError, OSError, ValueError, KeyError) as error:
            raise HTTPException(409, str(error)) from None

    @api.get("/job")
    def job() -> AdapterJob:
        return downloads.job

    @api.post("/stop")
    def stop() -> AdapterJob:
        return downloads.stop()

    return api
