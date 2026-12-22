"""On-demand loopback MLflow and Optuna Dashboard servers for local experiments."""

from __future__ import annotations

import asyncio
import importlib.metadata
import importlib.util
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import httpx
from pydantic import BaseModel, ConfigDict

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext

if TYPE_CHECKING:
    from fastapi import APIRouter

ServiceState = Literal["stopped", "starting", "ready", "failed"]


class StoragePaths(BaseModel):
    root: str
    mlflow_db: str
    mlflow_uri: str
    artifact_root: str
    optuna_db: str
    optuna_uri: str


class PackageInfo(BaseModel):
    name: str
    installed: bool
    version: str | None = None


class ServiceStatus(BaseModel):
    state: ServiceState
    url: str | None = None
    pid: int | None = None
    message: str = ""
    storage: str | None = None


class OptunaDatabase(BaseModel):
    label: str
    path: str
    uri: str
    exists: bool


class TrackingStatus(BaseModel):
    environment: Literal["testing", "production"]
    paths: StoragePaths
    packages: list[PackageInfo]
    mlflow: ServiceStatus
    optuna_dashboard: ServiceStatus
    optuna_databases: list[OptunaDatabase]
    install_hint: str


class OptunaStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    db_path: str | None = None


def tracking_root(context: ApplicationContext) -> Path:
    env = "testing" if context.testing else "production"
    return context.paths.root / "data" / "tracking" / env


def storage_paths(context: ApplicationContext) -> StoragePaths:
    root = tracking_root(context)
    mlflow_db = root / "mlflow.db"
    artifacts = root / "artifacts"
    optuna_db = root / "optuna.db"
    return StoragePaths(
        root=str(root),
        mlflow_db=str(mlflow_db),
        mlflow_uri=f"sqlite:///{mlflow_db}",
        artifact_root=artifacts.as_uri(),
        optuna_db=str(optuna_db),
        optuna_uri=f"sqlite:///{optuna_db}",
    )


def ensure_storage_dirs(context: ApplicationContext) -> StoragePaths:
    paths = storage_paths(context)
    root = Path(paths.root)
    artifacts = root / "artifacts"
    root.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    with suppress(OSError):
        root.chmod(0o700)
        artifacts.chmod(0o700)
    return paths


def notebook_env(context: ApplicationContext) -> dict[str, str]:
    """Return environment variables binding managed notebooks to the local tracking store."""
    paths = storage_paths(context)
    return {
        "MLFLOW_TRACKING_URI": paths.mlflow_uri,
        "MLFLOW_ARTIFACT_ROOT": paths.artifact_root,
        "FINTHESIS_OPTUNA_STORAGE": paths.optuna_uri,
    }


def _package_info(dist_name: str, import_name: str) -> PackageInfo:
    installed = False
    with suppress(ModuleNotFoundError, ValueError):
        installed = importlib.util.find_spec(import_name) is not None
    version: str | None = None
    if installed:
        with suppress(importlib.metadata.PackageNotFoundError):
            version = importlib.metadata.version(dist_name)
    return PackageInfo(name=dist_name, installed=installed, version=version)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _executable(name: str) -> str:
    sibling = Path(sys.executable).parent / name
    if sibling.is_file():
        return str(sibling)
    found = shutil.which(name)
    if found:
        return found
    raise FinThesisError(
        f"{name} is not installed. Install optional tracking support with: uv sync --extra tracking"
    )


def _discover_optuna_dbs(context: ApplicationContext) -> list[OptunaDatabase]:
    paths = storage_paths(context)
    default_db = Path(paths.optuna_db)
    results: list[OptunaDatabase] = [
        OptunaDatabase(
            label="Workspace Optuna store",
            path=str(default_db),
            uri=f"sqlite:///{default_db}",
            exists=default_db.is_file(),
        )
    ]
    research_dir = context.paths.root / "research"
    if research_dir.is_dir():
        for candidate in sorted(research_dir.rglob("*.db")):
            if candidate.is_symlink() or not candidate.is_file():
                continue
            if candidate.name in {"optuna.db", "trials.db"}:
                rel = candidate.relative_to(context.paths.root)
                results.append(
                    OptunaDatabase(
                        label=str(rel),
                        path=str(candidate),
                        uri=f"sqlite:///{candidate}",
                        exists=True,
                    )
                )
    return results


def _validate_optuna_db(context: ApplicationContext, raw_path: str | None) -> Path:
    paths = ensure_storage_dirs(context)
    if not raw_path:
        return Path(paths.optuna_db)
    candidate = Path(raw_path).expanduser().resolve()
    allowed_roots = (
        Path(paths.root).resolve(),
        (context.paths.root / "research").resolve(),
    )
    if candidate.suffix != ".db" or not any(
        candidate.is_relative_to(base) for base in allowed_roots
    ):
        raise FinThesisError("Choose an Optuna SQLite database inside this workspace.")
    return candidate


@dataclass
class _ManagedProcess:
    proc: subprocess.Popen[bytes]
    url: str
    storage: str
    error: str = ""

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=4)


class TrackingSupervisor:
    """Supervises at most one local loopback MLflow server and one Optuna Dashboard."""

    def __init__(self, context: ApplicationContext) -> None:
        self._context = context
        self._lock = threading.Lock()
        self._mlflow: _ManagedProcess | None = None
        self._optuna: _ManagedProcess | None = None

    def _service_status(self, entry: _ManagedProcess | None, name: str) -> ServiceStatus:
        if entry is None:
            return ServiceStatus(state="stopped", message=f"{name} is not running.")
        if entry.alive():
            return ServiceStatus(
                state="ready",
                url=entry.url,
                pid=entry.proc.pid,
                message=f"Running locally at {entry.url}",
                storage=entry.storage,
            )
        code = entry.proc.returncode
        return ServiceStatus(
            state="failed",
            message=entry.error or f"{name} exited unexpectedly (code {code}).",
            storage=entry.storage,
        )

    def status(self) -> TrackingStatus:
        with self._lock:
            return TrackingStatus(
                environment="testing" if self._context.testing else "production",
                paths=storage_paths(self._context),
                packages=[
                    _package_info("mlflow", "mlflow"),
                    _package_info("optuna", "optuna"),
                    _package_info("optuna-integration", "optuna_integration.mlflow"),
                    _package_info("optuna-dashboard", "optuna_dashboard"),
                ],
                mlflow=self._service_status(self._mlflow, "MLflow"),
                optuna_dashboard=self._service_status(self._optuna, "Optuna Dashboard"),
                optuna_databases=_discover_optuna_dbs(self._context),
                install_hint="uv sync --extra tracking",
            )

    def start_mlflow(self) -> ServiceStatus:
        with self._lock:
            if self._mlflow is not None and self._mlflow.alive():
                return self._service_status(self._mlflow, "MLflow")
            if importlib.util.find_spec("mlflow") is None:
                raise FinThesisError(
                    "MLflow is not installed. Install optional tracking support with: uv sync --extra tracking"
                )
            paths = ensure_storage_dirs(self._context)
            port = _free_port()
            url = f"http://127.0.0.1:{port}"
            cmd = [
                _executable("mlflow"),
                "server",
                "--backend-store-uri",
                paths.mlflow_uri,
                "--default-artifact-root",
                paths.artifact_root,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "1",
            ]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            entry = _ManagedProcess(proc=proc, url=url, storage=paths.mlflow_uri)
            self._mlflow = entry
        if not _wait_http(url + "/health", entry, timeout=25.0):
            with self._lock:
                entry.error = _read_stderr(entry.proc) or "MLflow server failed to start."
                entry.stop()
                return self._service_status(entry, "MLflow")
        with self._lock:
            return self._service_status(entry, "MLflow")

    def stop_mlflow(self) -> ServiceStatus:
        with self._lock:
            if self._mlflow is not None:
                self._mlflow.stop()
                self._mlflow = None
            return self._service_status(None, "MLflow")

    def start_optuna(self, db_path: str | None = None) -> ServiceStatus:
        with self._lock:
            target = _validate_optuna_db(self._context, db_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            uri = f"sqlite:///{target}"
            if self._optuna is not None and self._optuna.alive() and self._optuna.storage == uri:
                return self._service_status(self._optuna, "Optuna Dashboard")
            if self._optuna is not None:
                self._optuna.stop()
                self._optuna = None
            if importlib.util.find_spec("optuna_dashboard") is None:
                raise FinThesisError(
                    "optuna-dashboard is not installed. Install optional tracking support with: uv sync --extra tracking"
                )
            port = _free_port()
            url = f"http://127.0.0.1:{port}"
            cmd = [
                _executable("optuna-dashboard"),
                uri,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            entry = _ManagedProcess(proc=proc, url=url, storage=uri)
            self._optuna = entry
        if not _wait_http(url + "/", entry, timeout=20.0):
            with self._lock:
                entry.error = _read_stderr(entry.proc) or "Optuna Dashboard failed to start."
                entry.stop()
                return self._service_status(entry, "Optuna Dashboard")
        with self._lock:
            return self._service_status(entry, "Optuna Dashboard")

    def stop_optuna(self) -> ServiceStatus:
        with self._lock:
            if self._optuna is not None:
                self._optuna.stop()
                self._optuna = None
            return self._service_status(None, "Optuna Dashboard")

    def shutdown(self) -> None:
        with self._lock:
            for entry in (self._mlflow, self._optuna):
                if entry is not None:
                    entry.stop()
            self._mlflow = None
            self._optuna = None


def _read_stderr(proc: subprocess.Popen[bytes]) -> str:
    if proc.stderr is None or proc.poll() is None:
        return ""
    with suppress(OSError):
        raw = proc.stderr.read().decode(errors="replace").strip()
        return raw.splitlines()[-1][:240] if raw else ""
    return ""


def _wait_http(url: str, entry: _ManagedProcess, *, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=1.5) as client:
        while time.monotonic() < deadline:
            if not entry.alive():
                return False
            with suppress(httpx.HTTPError):
                response = client.get(url)
                if response.status_code < 500:
                    return True
            time.sleep(0.25)
    return False


def router(context: ApplicationContext, supervisor: TrackingSupervisor) -> APIRouter:
    from fastapi import APIRouter

    routes = APIRouter(prefix="/tracking")

    @routes.get("/status")
    async def status() -> TrackingStatus:
        return supervisor.status()

    @routes.post("/mlflow/start")
    async def mlflow_start() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.start_mlflow)

    @routes.post("/mlflow/stop")
    async def mlflow_stop() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.stop_mlflow)

    @routes.post("/optuna/start")
    async def optuna_start(body: OptunaStartRequest) -> ServiceStatus:
        return await asyncio.to_thread(supervisor.start_optuna, body.db_path)

    @routes.post("/optuna/stop")
    async def optuna_stop() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.stop_optuna)

    return routes
