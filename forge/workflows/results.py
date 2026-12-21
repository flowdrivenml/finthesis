"""Small projections of native progress events and retained workflow evidence."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from forge.orchestration.registry import rows, status_of
from forge.orchestration.run_summary import mapping
from forge.workflows.models import Family, WorkflowError


@dataclass(frozen=True, slots=True)
class Progress:
    """Operation transition or stage snapshot, with the original event for detail."""

    action: str
    run_id: str | None
    state: str
    stage: str | None = None
    snapshot: object = field(default=None, repr=False)


type Observer = Callable[[Progress], None] | None


def _details(value: object) -> tuple[object, ...]:
    if isinstance(value, (tuple, list)):
        return tuple(cast(tuple[object, ...] | list[object], value))
    return () if value is None else (value,)


def _ids(values: list[object]) -> tuple[int, ...]:
    return tuple(dict.fromkeys(value for value in values if type(value) is int and value > 0))


@dataclass(frozen=True, slots=True)
class Result:
    """References produced by one call. The native report remains available without copying data."""

    family: Family
    action: str
    status: str
    run_id: str | None
    registry_id: str = field(repr=False)
    data_root: Path = field(repr=False)
    report: dict[str, Any] = field(repr=False)
    archive_ids: tuple[int, ...] = field(default=(), repr=False)
    monitor_warning: str = field(default="", repr=False, compare=False)

    def require_success(self) -> "Result":
        """Reject failed, interrupted, blocked, partial or indeterminate operations."""
        if self.status not in {
            "completed",
            "valid",
            "planned",
            "prepared",
            "ready",
            "inspected",
            "mapped",
        }:
            detail = self.report.get("error") or self.blockers
            raise WorkflowError(
                f"{self.family} {self.action} returned {self.status}."
                + (f" {detail}" if detail else ""),
                action=self.action,
                run_id=self.run_id,
            )
        return self

    @property
    def warnings(self) -> tuple[object, ...]:
        return (
            _details(self.report.get("warnings"))
            + _details(self.report.get("execution_registry_warning"))
            + _details(self.monitor_warning or None)
        )

    @property
    def blockers(self) -> tuple[object, ...]:
        return _details(self.report.get("blockers") or self.report.get("compatibility_blockers"))

    @property
    def prepared_path(self) -> Path | None:
        """A retained batch or job path, when preparation produced one."""
        path = self.report.get("batch_path") or self.report.get("job_path")
        return Path(path) if path else None

    def stage(self, name: str) -> Mapping[str, object]:
        """Get a pipeline stage's retained result, or the standalone operation report."""
        if self.family != "pipeline":
            return self.report if name == self.family else {}
        return mapping(mapping(mapping(self.report.get("stages")).get(name)).get("result"))

    def _primary(self) -> Mapping[str, object]:
        return self.stage("merge") or self.stage("normalize") or self.report

    @property
    def publication_ids(self) -> tuple[int, ...]:
        """Registered outputs of the last primary-file stage, excluding input bindings."""
        values = self._primary().get("publications")
        publications = rows(values) or [mapping(item) for item in mapping(values).values()]
        return _ids([p.get("publication_id") for p in publications])

    @property
    def file_ids(self) -> tuple[int, ...]:
        return _ids(list(mapping(self._primary().get("catalogue_dataset_ids")).values()))

    @property
    def output_refs(self) -> tuple[str, ...]:
        """Indexed conversion outputs, excluding unindexed files and source publications."""
        return tuple(
            key
            for job in rows(self.stage("convert").get("jobs"))
            if job.get("status") == "complete"
            and job.get("indexing") == "complete"
            and job.get("publication")
            and isinstance(key := job.get("work_key"), str)
        )

    @classmethod
    def from_report(
        cls,
        family: Family,
        action: str,
        report: dict[str, Any],
        registry_id: str,
        data_root: Path,
        run_id: str | None = None,
        imported: tuple[int, ...] = (),
    ) -> "Result":
        status = status_of(report, action)
        if status == "unknown" or (
            action == "register"
            and report.get("registration") == "pending"
            and not report.get("status")
            and not report.get("state")
        ):
            state = report.get("state") or report.get("status")
            if action == "register" and not state:
                state = report.get("registration")
            status = str(
                state
                or {"plan": "planned", "inspect": "inspected", "validate": "valid"}.get(
                    action, "unknown"
                )
            )
        identity = report.get("logical_run_id") or report.get("run_id") or run_id
        archives = rows(mapping(report.get("selection")).get("archives")) + rows(
            report.get("copies")
        )
        ids = _ids([entry.get("local_archive_id") for entry in archives] + list(imported))
        return cls(
            family,
            action,
            status,
            str(identity) if identity else None,
            registry_id,
            data_root,
            report,
            ids,
        )


def document(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise WorkflowError("Expected a workflow report.")
    return cast(dict[str, Any], value)
