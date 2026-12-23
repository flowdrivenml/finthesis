"""Unified MLflow tracking storage and supervised loopback dashboard services."""

from __future__ import annotations

import asyncio
import importlib.metadata
import importlib.util
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict

from forge.lab import Research, projects
from forge.lab.optimization import baselines
from forge.shared.database.sqlite import connect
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
    artifact_dir: str


class PackageInfo(BaseModel):
    name: str
    kind: Literal["service", "library"]
    installed: bool
    version: str | None = None
    location: str | None = None


class ServiceStatus(BaseModel):
    state: ServiceState
    url: str | None = None
    pid: int | None = None
    message: str = ""
    owner: Literal["studio", "none"] = "none"
    is_snapshot: bool = False
    snapshot_at: str | None = None
    study_id: str | None = None
    study_name: str | None = None
    project_name: str | None = None


class ManagedStudyInfo(BaseModel):
    study_id: str
    name: str
    project_id: str
    project_name: str
    trials: int
    directions: list[str]
    last_activity: str | None = None
    has_storage: bool


class DiagnosticsEntry(BaseModel):
    name: str
    kind: Literal["service", "library"]
    installed: bool
    version: str | None = None
    location: str | None = None
    status: ServiceStatus | None = None
    storage: str | None = None
    artifact_dir: str | None = None


class ResearchDiagnostics(BaseModel):
    environment: Literal["testing", "production"]
    paths: StoragePaths
    entries: list[DiagnosticsEntry]


class TrackingStatus(BaseModel):
    environment: Literal["testing", "production"]
    paths: StoragePaths
    packages: list[PackageInfo]
    mlflow: ServiceStatus
    optuna_dashboard: ServiceStatus
    studies: list[ManagedStudyInfo]


class OptunaOpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str | None = None
    study_id: str | None = None


def tracking_root(context: ApplicationContext) -> Path:
    """Authoritative environment-isolated root directory for MLflow tracking."""
    env = "testing" if context.testing else "production"
    return (context.paths.root / "data" / "tracking" / env).resolve()


def storage_paths(context: ApplicationContext) -> StoragePaths:
    root = tracking_root(context)
    mlflow_db = root / "mlflow.db"
    artifacts = root / "artifacts"
    return StoragePaths(
        root=str(root),
        mlflow_db=str(mlflow_db),
        mlflow_uri=f"sqlite:///{mlflow_db}",
        artifact_root=artifacts.as_uri(),
        artifact_dir=str(artifacts),
    )


def ensure_storage_dirs(context: ApplicationContext) -> StoragePaths:
    paths = storage_paths(context)
    root = Path(paths.root)
    artifacts = Path(paths.artifact_dir)
    root.mkdir(parents=True, exist_ok=True)
    artifacts.mkdir(parents=True, exist_ok=True)
    with suppress(OSError):
        root.chmod(0o700)
        artifacts.chmod(0o700)
    return paths


def notebook_env(context: ApplicationContext) -> dict[str, str]:
    """Bind managed notebooks to the single authoritative MLflow tracking store."""
    paths = ensure_storage_dirs(context)
    return {
        "MLFLOW_TRACKING_URI": paths.mlflow_uri,
        "MLFLOW_ARTIFACT_ROOT": paths.artifact_root,
        "FINTHESIS_TRACKING_DIR": paths.root,
    }


def _package_info(
    dist_name: str, import_name: str, kind: Literal["service", "library"]
) -> PackageInfo:
    installed = False
    location: str | None = None
    with suppress(ModuleNotFoundError, ValueError):
        spec = importlib.util.find_spec(import_name)
        if spec is not None:
            installed = True
            location = spec.origin
    version: str | None = None
    if installed:
        with suppress(importlib.metadata.PackageNotFoundError):
            version = importlib.metadata.version(dist_name)
    return PackageInfo(
        name=dist_name,
        kind=kind,
        installed=installed,
        version=version,
        location=location,
    )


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
        f"{name} is unavailable in the Studio runtime. Rerun ./install.sh to repair it."
    )


def _study_db_path(project: Research, study_id: str) -> Path:
    return project.experiments / "studies" / study_id / "optuna" / "trials.db"


def _read_study_summary(db_path: Path) -> tuple[int, str | None]:
    """Read trial count and latest timestamp from a managed Optuna DB without writing."""
    if not db_path.is_file():
        return 0, None
    try:
        uri = f"file:{db_path}?mode=ro"
        with closing(connect(uri, uri=True, timeout=2.0)) as conn:
            row = conn.execute(
                "SELECT COUNT(*), MAX(COALESCE(datetime_complete, datetime_start)) FROM trials"
            ).fetchone()
            if row:
                return int(row[0] or 0), str(row[1]) if row[1] else None
    except sqlite3.Error:
        return 0, None
    return 0, None


def list_managed_studies(
    context: ApplicationContext, *, project_id: str | None = None
) -> list[ManagedStudyInfo]:
    """Discover managed Optuna studies through the official project & baseline indexes."""
    results: list[ManagedStudyInfo] = []
    inventory = projects.discover(context.paths)
    for item in inventory.projects:
        if project_id and item.id != project_id:
            continue
        with suppress(OSError, ValueError, FinThesisError):
            research = Research.open(
                item.id, root=context.paths.root, data_root=context.paths.data_root
            )
            offset = 0
            while True:
                page = baselines.discover(research, offset=offset, limit=50)
                for raw in page.get("studies", []):
                    sid = str(raw.get("study_id") or "")
                    if not sid:
                        continue
                    with suppress(ValueError):
                        UUID(sid)
                        db_path = _study_db_path(research, sid)
                        trials, last_activity = _read_study_summary(db_path)
                        objectives = cast(list[object], raw.get("objectives") or [])
                        directions = [
                            str(cast(dict[str, object], obj).get("direction", "maximize"))
                            for obj in objectives
                            if isinstance(obj, dict)
                        ]
                        name = str(raw.get("label") or raw.get("name") or f"Study {sid[:8]}")
                        results.append(
                            ManagedStudyInfo(
                                study_id=sid,
                                name=name,
                                project_id=item.id,
                                project_name=item.name,
                                trials=trials,
                                directions=directions or ["maximize"],
                                last_activity=last_activity,
                                has_storage=db_path.is_file(),
                            )
                        )
                next_offset = page.get("next_offset")
                if next_offset is None or next_offset <= offset:
                    break
                offset = int(next_offset)
    results.sort(key=lambda s: s.last_activity or "", reverse=True)
    return results


def _backup_sqlite(source: Path, destination: Path) -> None:
    """Create a consistent read-only snapshot using SQLite's online backup API."""
    src_uri = f"file:{source}?mode=ro"
    with closing(connect(src_uri, uri=True, timeout=5.0)) as src_conn:
        with closing(connect(str(destination), timeout=5.0)) as dst_conn:
            src_conn.backup(dst_conn)


@dataclass
class _ManagedProcess:
    proc: subprocess.Popen[bytes]
    url: str
    storage: str
    error: str = ""
    snapshot_dir: Path | None = None
    snapshot_at: str | None = None
    study_id: str | None = None
    study_name: str | None = None
    project_name: str | None = None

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
        if self.snapshot_dir is not None:
            shutil.rmtree(self.snapshot_dir, ignore_errors=True)
            self.snapshot_dir = None


class TrackingSupervisor:
    """Supervises loopback MLflow and snapshot-isolated Optuna Dashboard processes."""

    def __init__(self, context: ApplicationContext) -> None:
        self._context = context
        self._lock = threading.Lock()
        self._mlflow_flight = threading.Lock()
        self._optuna_flight = threading.Lock()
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
                owner="studio",
                is_snapshot=entry.snapshot_dir is not None,
                snapshot_at=entry.snapshot_at,
                study_id=entry.study_id,
                study_name=entry.study_name,
                project_name=entry.project_name,
            )
        code = entry.proc.returncode
        return ServiceStatus(
            state="failed",
            message=entry.error or f"{name} exited unexpectedly (code {code}).",
            owner="studio",
            is_snapshot=entry.snapshot_dir is not None,
            snapshot_at=entry.snapshot_at,
            study_id=entry.study_id,
            study_name=entry.study_name,
            project_name=entry.project_name,
        )

    def _packages(self) -> list[PackageInfo]:
        return [
            _package_info("marimo", "marimo", "service"),
            _package_info("jupyterlab", "jupyterlab", "service"),
            _package_info("mlflow", "mlflow", "service"),
            _package_info("optuna", "optuna", "library"),
            _package_info("optuna-integration", "optuna_integration.mlflow", "library"),
            _package_info("optuna-dashboard", "optuna_dashboard", "service"),
        ]

    def status(self, *, include_studies: bool = False) -> TrackingStatus:
        with self._lock:
            mlflow_status = self._service_status(self._mlflow, "MLflow")
            optuna_status = self._service_status(self._optuna, "Optuna Dashboard")
        return TrackingStatus(
            environment="testing" if self._context.testing else "production",
            paths=storage_paths(self._context),
            packages=self._packages(),
            mlflow=mlflow_status,
            optuna_dashboard=optuna_status,
            studies=list_managed_studies(self._context) if include_studies else [],
        )

    def diagnostics(self) -> ResearchDiagnostics:
        paths = storage_paths(self._context)
        pkgs = {p.name: p for p in self._packages()}
        with self._lock:
            mlflow_status = self._service_status(self._mlflow, "MLflow")
            optuna_status = self._service_status(self._optuna, "Optuna Dashboard")
        entries: list[DiagnosticsEntry] = [
            DiagnosticsEntry(
                name="marimo",
                kind="service",
                installed=pkgs["marimo"].installed,
                version=pkgs["marimo"].version,
                location=pkgs["marimo"].location,
            ),
            DiagnosticsEntry(
                name="JupyterLab",
                kind="service",
                installed=pkgs["jupyterlab"].installed,
                version=pkgs["jupyterlab"].version,
                location=pkgs["jupyterlab"].location,
            ),
            DiagnosticsEntry(
                name="MLflow",
                kind="service",
                installed=pkgs["mlflow"].installed,
                version=pkgs["mlflow"].version,
                location=pkgs["mlflow"].location,
                status=mlflow_status,
                storage=paths.mlflow_uri,
                artifact_dir=paths.artifact_dir,
            ),
            DiagnosticsEntry(
                name="Optuna",
                kind="library",
                installed=pkgs["optuna"].installed,
                version=pkgs["optuna"].version,
                location=pkgs["optuna"].location,
            ),
            DiagnosticsEntry(
                name="Optuna Dashboard",
                kind="service",
                installed=pkgs["optuna-dashboard"].installed,
                version=pkgs["optuna-dashboard"].version,
                location=pkgs["optuna-dashboard"].location,
                status=optuna_status,
            ),
        ]
        return ResearchDiagnostics(
            environment="testing" if self._context.testing else "production",
            paths=paths,
            entries=entries,
        )

    def start_mlflow(self) -> ServiceStatus:
        with self._mlflow_flight:
            with self._lock:
                if self._mlflow is not None and self._mlflow.alive():
                    return self._service_status(self._mlflow, "MLflow")
            with suppress(ModuleNotFoundError, ValueError):
                if importlib.util.find_spec("mlflow") is None:
                    raise FinThesisError(
                        "MLflow is unavailable in the Studio runtime. Rerun ./install.sh to repair it."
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
            with self._lock:
                self._mlflow = entry
            if not _wait_http(url + "/health", entry, timeout=30.0):
                with self._lock:
                    entry.error = (
                        _read_stderr(entry.proc) or "MLflow server failed to become ready."
                    )
                    entry.stop()
                    return self._service_status(entry, "MLflow")
            with self._lock:
                return self._service_status(entry, "MLflow")

    def stop_mlflow(self) -> ServiceStatus:
        with self._mlflow_flight:
            with self._lock:
                if self._mlflow is not None:
                    self._mlflow.stop()
                    self._mlflow = None
                return self._service_status(None, "MLflow")

    def start_optuna_study(
        self, *, project_id: str, study_id: str, force_refresh: bool = False
    ) -> ServiceStatus:
        """Open a safe read-only SQLite backup snapshot of a managed study in Optuna Dashboard."""
        with self._optuna_flight:
            UUID(study_id)
            research = Research.open(
                project_id, root=self._context.paths.root, data_root=self._context.paths.data_root
            )
            db_path = _study_db_path(research, study_id)
            if not db_path.is_file():
                raise FinThesisError("This study does not have persistent trial storage yet.")
            studies = [
                s
                for s in list_managed_studies(self._context, project_id=project_id)
                if s.study_id == study_id
            ]
            study_name = studies[0].name if studies else f"Study {study_id[:8]}"
            with self._lock:
                if (
                    not force_refresh
                    and self._optuna is not None
                    and self._optuna.alive()
                    and self._optuna.study_id == study_id
                ):
                    return self._service_status(self._optuna, "Optuna Dashboard")
                if self._optuna is not None:
                    self._optuna.stop()
                    self._optuna = None
            with suppress(ModuleNotFoundError, ValueError):
                if importlib.util.find_spec("optuna_dashboard") is None:
                    raise FinThesisError(
                        "Optuna Dashboard is unavailable in the Studio runtime. Rerun ./install.sh to repair it."
                    )
            snap_dir = Path(tempfile.mkdtemp(prefix="finthesis-optuna-snap-"))
            snap_db = snap_dir / "trials-snapshot.db"
            try:
                _backup_sqlite(db_path, snap_db)
            except sqlite3.Error as exc:
                shutil.rmtree(snap_dir, ignore_errors=True)
                raise FinThesisError(
                    "Could not create a consistent snapshot of the study database."
                ) from exc
            port = _free_port()
            url = f"http://127.0.0.1:{port}"
            cmd = [
                _executable("optuna-dashboard"),
                f"sqlite:///{snap_db}",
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
            entry = _ManagedProcess(
                proc=proc,
                url=url,
                storage=str(snap_db),
                snapshot_dir=snap_dir,
                snapshot_at=datetime.now(UTC).isoformat(),
                study_id=study_id,
                study_name=study_name,
                project_name=research.project.name,
            )
            with self._lock:
                self._optuna = entry
            if not _wait_http(url + "/", entry, timeout=25.0):
                with self._lock:
                    entry.error = _read_stderr(entry.proc) or "Optuna Dashboard failed to start."
                    entry.stop()
                    return self._service_status(entry, "Optuna Dashboard")
            with self._lock:
                return self._service_status(entry, "Optuna Dashboard")

    def stop_optuna(self) -> ServiceStatus:
        with self._optuna_flight:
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
            time.sleep(0.2)
    return False


def router(context: ApplicationContext, supervisor: TrackingSupervisor) -> APIRouter:
    from fastapi import APIRouter

    routes = APIRouter(prefix="/tracking")

    @routes.get("/status")
    async def status(include_studies: bool = False) -> TrackingStatus:
        return await asyncio.to_thread(supervisor.status, include_studies=include_studies)

    @routes.get("/diagnostics")
    async def diagnostics() -> ResearchDiagnostics:
        return await asyncio.to_thread(supervisor.diagnostics)

    @routes.get("/studies")
    async def studies(project_id: str | None = None) -> list[ManagedStudyInfo]:
        return await asyncio.to_thread(list_managed_studies, context, project_id=project_id)

    @routes.post("/mlflow/open")
    @routes.post("/mlflow/start")
    async def mlflow_open() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.start_mlflow)

    @routes.post("/mlflow/stop")
    async def mlflow_stop() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.stop_mlflow)

    @routes.post("/optuna/open")
    async def optuna_open(body: OptunaOpenRequest) -> ServiceStatus:
        if not body.project_id or not body.study_id:
            raise FinThesisError("Choose a managed study to open in Optuna Dashboard.")
        return await asyncio.to_thread(
            supervisor.start_optuna_study,
            project_id=body.project_id,
            study_id=body.study_id,
        )

    @routes.post("/optuna/refresh")
    async def optuna_refresh(body: OptunaOpenRequest) -> ServiceStatus:
        if not body.project_id or not body.study_id:
            raise FinThesisError("Choose a managed study to refresh.")
        return await asyncio.to_thread(
            supervisor.start_optuna_study,
            project_id=body.project_id,
            study_id=body.study_id,
            force_refresh=True,
        )

    @routes.post("/optuna/stop")
    async def optuna_stop() -> ServiceStatus:
        return await asyncio.to_thread(supervisor.stop_optuna)

    return routes
