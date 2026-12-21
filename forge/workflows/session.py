"""Registry and ownership scope for public, in-process workflow calls."""

import asyncio
import json
import os
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from forge.application.actions import BY_KEY, Values, read_only
from forge.application.workflows import workflow
from forge.datasets.catalog import ManagedRegistry
from forge.historical.archives.storage.files import disk
from forge.historical.authoring import publish_new, recipe_writer
from forge.historical.engine import monitor as engine_monitor
from forge.historical.pipelines.progress import PipelineSnapshot
from forge.orchestration.registry import Execution, execution_started
from forge.shared.config.library import resolve_config_file
from forge.shared.database.connection import (
    database_environment,
    pinned_registry,
    selected_registry_id,
)
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext
from forge.workflows.models import FAMILIES, Family, WorkflowError
from forge.workflows.results import Observer, Progress, Result, document

type Monitor = Literal["terminal"] | None


def validate_monitor(mode: object) -> None:
    if mode is not None and mode != "terminal":
        raise WorkflowError("Use monitor='terminal' for a separate terminal, or omit monitor.")


class _Events:
    """Observe direct events and the pipeline's pull-based progress source."""

    def __init__(self, action: str, observer: Observer):
        self.action = action
        self.observer = observer
        self.run_id: str | None = None
        self.timer: asyncio.TimerHandle | None = None
        self.parent = execution_started.get()

    def started(self, execution: Execution) -> None:
        if self.parent:
            self.parent(execution)
        self.run_id = execution.id
        self.emit("running")

    def emit(self, state: str, stage: str | None = None, snapshot: object = None) -> None:
        if self.observer:
            try:
                self.observer(Progress(self.action, self.run_id, state, stage, snapshot))
            except Exception:
                # Match archive observers: a display failure cannot change execution evidence.
                self.observer = None

    def observe(self, value: object) -> None:
        if callable(value):
            self._poll(cast(Callable[[], PipelineSnapshot], value))
        else:
            self.emit(
                "running",
                str(value) if isinstance(value, str) else getattr(value, "phase", None),
                value,
            )

    def _poll(self, snapshot: Callable[[], PipelineSnapshot]) -> None:
        event = snapshot()
        self.run_id = event.run_id
        self.emit(event.state, event.active_stage, event)
        if self.observer:
            self.timer = asyncio.get_running_loop().call_later(0.25, self._poll, snapshot)

    def close(self) -> None:
        if self.timer:
            self.timer.cancel()


def _imports(path: Path) -> tuple[int, ...]:
    with path.open(encoding="utf-8") as stream:
        return tuple(
            identity
            for line in stream
            if type(identity := json.loads(line).get("local_archive_id")) is int
        )


@dataclass
class Session:
    context: ApplicationContext
    managed: ManagedRegistry | None
    identity: str | None

    @property
    def paths(self) -> ProjectPaths:
        return self.context.paths

    def check_environment(self) -> None:
        if ManagedRegistry.current() != self.managed:
            raise WorkflowError(
                "Managed research environment changed. Restart the notebook server."
            )
        root = os.environ.get("FINTHESIS_RESEARCH_DATA_ROOT")
        if self.managed and (
            self.managed.testing != self.context.testing
            or self.identity != self.managed.identity
            or not root
            or Path(root).resolve() != self.paths.data_root.resolve()
        ):
            raise WorkflowError("Use the notebook's original registry and data root.")

    @asynccontextmanager
    async def scope(self, *, write: bool = False, action: str | None = None) -> AsyncGenerator[str]:
        try:
            self.check_environment()
            with (
                WorkspaceOwnership(self.paths) if write else nullcontext(),
                database_environment(testing=self.context.testing),
            ):
                # Respect an enclosing identity pin before installing our own.
                actual = await selected_registry_id(self.paths.root)
                if self.identity is not None and actual != self.identity:
                    raise WorkflowError("The selected registry identity changed.", action=action)
                self.identity = actual
                with pinned_registry(actual):
                    yield actual
        except WorkflowError:
            raise
        except (FinThesisError, OSError, ValueError) as exc:
            raise WorkflowError(str(exc), action=action) from exc

    def check_result(self, result: Result) -> None:
        if result.registry_id != self.identity or result.data_root != self.paths.data_root:
            raise WorkflowError("Choose a result from this registry and data root.")
        result.require_success()

    @contextmanager
    def _source(self, family: Family, name: str, text: str | None, loaded: bool) -> Generator[str]:
        if text is None:
            yield name
            return
        directory = self.paths.workflow_dir(FAMILIES[family][0])
        if loaded:
            path = resolve_config_file(directory, name)
            with recipe_writer(path):
                if path.read_bytes() != text.encode():
                    raise WorkflowError("Recipe changed. Load and review it again.")
                yield name
            return
        # The same services read, hash and retain submitted bytes for all callers.
        # Inline recipes have no persistent editable library entry.
        path = resolve_config_file(directory, f"{name[:80]}_{uuid4().hex}")
        publish_new(path, text)
        saved = path.stat()
        try:
            yield path.stem
        finally:
            if (
                path.exists()
                and path.lstat().st_ino == saved.st_ino
                and path.read_bytes() == text.encode()
            ):
                path.unlink()

    async def invoke(
        self,
        family: Family,
        action: str,
        name: str,
        *,
        text: str | None = None,
        loaded: bool = False,
        progress: Observer = None,
        monitor: Monitor = None,
        options: Values | None = None,
    ) -> Result:
        if monitor is not None:
            validate_monitor(monitor)
            if (
                family not in {"normalize", "merge", "convert", "pipeline"}
                or action not in {"run", "resume"}
                or (options and options.get("stop_after"))
            ):
                raise WorkflowError("A terminal monitor requires a Rust processing run.")
        values: Values = dict(options or {})
        operation = action
        if action == "plan" and family in {"normalize", "merge", "convert"}:
            values["dry_run"] = True
            operation = "prepare"
        if family == "acquisition" and action == "run":
            operation = "download"
        key = f"{FAMILIES[family][1]} {operation}"
        events = _Events(key, progress)
        write = not read_only(BY_KEY[key], values)
        async with self.scope(write=write, action=key) as identity:
            with self._source(family, name, text, loaded) as reference:
                values["reference"] = reference
                token = execution_started.set(events.started)
                try:
                    events.emit("starting")
                    async with engine_monitor.observe(self.paths, family, monitor) as session:
                        report = document(await workflow(key, values, self.context, events.observe))
                        imported: tuple[int, ...] = ()
                        if family == "import" and action == "run" and report.get("events"):
                            imported = await disk(_imports, Path(report["events"]))
                        result = Result.from_report(
                            family,
                            action,
                            report,
                            identity,
                            self.paths.data_root,
                            events.run_id,
                            imported,
                        )
                        if session:
                            session.finish(result.status == "completed", result.status)
                    if session and session.warning:
                        result = replace(result, monitor_warning=session.warning)
                    events.run_id = result.run_id
                    events.emit(result.status)
                    return result
                except (FinThesisError, OSError, ValueError) as exc:
                    raise WorkflowError(str(exc), action=key, run_id=events.run_id) from exc
                finally:
                    events.close()
                    execution_started.reset(token)
