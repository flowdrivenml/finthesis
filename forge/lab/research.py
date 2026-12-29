"""Project-aware access for notebooks. Data is read with ``forge.datastore.data``."""

import os
import re
import stat
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from forge.lab import projects
from forge.shared.paths import ProjectPaths

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def timestamp_ns(value: int | str | datetime) -> int:
    if type(value) is int:
        result = value
    else:
        fraction = ""
        if isinstance(value, str):
            if re.fullmatch(r"-?\d+", value):
                return timestamp_ns(int(value))
            match = re.fullmatch(
                r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})",
                value,
            )
            if not match:
                raise ValueError(
                    "Use a timezone-aware ISO timestamp with at most nine fractional digits."
                )
            value, fraction = datetime.fromisoformat(match[1] + match[3]), match[2] or ""
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError("Use integer Unix nanoseconds or a timezone-aware timestamp.")
        delta = value - EPOCH
        result = (
            (delta.days * 86400 + delta.seconds) * 10**9
            + delta.microseconds * 1000
            + int(fraction.ljust(9, "0"))
        )
    if not -(2**63) <= result < 2**63:
        raise ValueError("Timestamp exceeds signed 64-bit nanoseconds.")
    return result


def bounds(start: Any, end: Any) -> tuple[int | None, int | None]:
    lo = timestamp_ns(start) if start is not None else None
    hi = timestamp_ns(end) if end is not None else None
    if lo is not None and hi is not None and lo >= hi:
        raise ValueError("Require start < end for a half-open interval.")
    return lo, hi


# The two shapes below describe inputs that results and studies recorded.
class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")


class RegisteredSource(Request):
    registry: UUID
    environment: Literal["testing", "production"]
    file_id: StrictInt | None = Field(default=None, gt=0, lt=2**63)
    publication_id: StrictInt | None = Field(default=None, gt=0, lt=2**63)
    output_ref: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def one_reference(self) -> Self:
        if sum(x is not None for x in (self.file_id, self.publication_id, self.output_ref)) != 1:
            raise ValueError("Specify exactly one registered file, publication or output.")
        return self


class StreamRequest(Request):
    stream_id: str = Field(min_length=1)
    kind: Literal["trades", "depth"]
    instrument_id: StrictInt | None = None
    instrument_namespace: str | None = Field(default=None, min_length=1)
    fingerprint: str | None = Field(default=None, min_length=1)
    start: StrictInt | None = None
    end: StrictInt | None = None
    time_field: Literal["event_timestamp_ns", "system_timestamp_ns"] = "event_timestamp_ns"

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        bounds(self.start, self.end)
        if self.instrument_id is not None and self.instrument_namespace is None:
            raise ValueError("An instrument ID requires its namespace.")
        return self


class _Notebook(BaseModel):
    metadata: dict[str, Any]


def _metadata(project: projects.Project, name: str) -> dict[str, Any]:
    if name not in projects.notebooks(project):
        raise ValueError("Expected a project notebook filename.")
    with ExitStack() as stack:
        parent = projects.checked_directory(stack, project)
        folder = os.open("notebooks", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        stack.callback(os.close, folder)
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("Expected a regular notebook.")
            return _Notebook.model_validate_json(stream.read()).metadata


@dataclass(frozen=True)
class Research:
    project: projects.Project
    paths: ProjectPaths
    configuration: Mapping[str, Any]
    notebook: Path | None
    notebook_metadata: Mapping[str, Any] | None
    @property
    def directory(self) -> Path:
        return self.project.directory

    @property
    def experiments(self) -> Path:
        return self.paths.root / "research/.experiments" / self.project.id

    @classmethod
    def open(
        cls,
        selector: str,
        *,
        root: Path | None = None,
        data_root: Path | None = None,
        notebook: str | None = None,
    ) -> Self:
        pinned = os.environ.get("FINTHESIS_RESEARCH_DATA_ROOT")
        if root is None and data_root is None:
            from forge.startup.context import build_context

            config = os.environ.get("FINTHESIS_RESEARCH_CONFIG")
            paths = build_context(config_file=Path(config) if config else None).paths
        else:
            if pinned and data_root is None:
                data_root = Path(pinned)
            paths = ProjectPaths.resolve(root=root, data_root=data_root)
        if pinned and paths.data_root != Path(pinned):
            raise ValueError("Research storage settings changed. Restart the managed server.")
        project = projects.resolve(paths, selector)
        if os.environ.get("FINTHESIS_RESEARCH_PROJECT", project.id) != project.id:
            raise ValueError("Open this notebook in its original research project.")
        metadata = _metadata(project, notebook) if notebook is not None else None
        path = project.directory / "notebooks" / notebook if notebook is not None else None
        return cls(project, paths, projects.configuration(project), path, metadata)

    @staticmethod
    def discover(*, root: Path | None = None) -> projects.Inventory:
        return projects.discover(ProjectPaths.resolve(root=root))
