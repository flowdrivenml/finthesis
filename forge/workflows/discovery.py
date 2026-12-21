"""Local discovery, evidence, and lazy dataset access in the selected workspace."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from forge.catalog import service as catalog
from forge.catalog.models import Exchange, Instrument, Specification
from forge.datasets import Dataset, MarketData
from forge.datasets.query import DatasetRequest, browse
from forge.historical.archives.storage.files import disk
from forge.historical.imports.formats import sample
from forge.historical.profiles import service as profiles
from forge.orchestration.registry import list_index
from forge.orchestration.runs import inspect_run_evidence, safe_reference
from forge.shared.database.connection import database_connection, database_dsn, database_purpose
from forge.workflows.models import WorkflowError
from forge.workflows.results import Result
from forge.workflows.session import Session


@dataclass(frozen=True, slots=True)
class Run:
    """One indexed run. Consult the report for retained attempt and stage evidence."""

    run_id: str
    operation: str
    action: str
    status: str
    recipe: str | None


@dataclass(frozen=True, slots=True)
class Runs:
    """Run history and evidence. Reading a report never resumes processing."""

    _session: Session = field(repr=False)

    async def list(
        self,
        *,
        operation: str | None = None,
        recipe: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Run, ...]:
        async with self._session.scope():
            index = await list_index(
                self._session.paths,
                limit=limit,
                offset=offset,
                operation=operation,
                recipe=recipe,
                status=status,
            )
            return tuple(
                Run(row["run_id"], row["operation"], row["action"], row["status"], row["recipe"])
                for row in index["runs"]
            )

    async def _read(
        self, run_id: str, action: Literal["show", "logs", "report"], limit: int
    ) -> dict[str, Any]:
        async with self._session.scope() as registry:
            paths = self._session.paths
            name, legacy = safe_reference(run_id)
            # Unindexed legacy directories are shared by both environments. Only
            # their report can authorize reading the associated event stream.
            inspect_logs = legacy and action == "logs"
            result = await inspect_run_evidence(
                paths, name, action="show" if inspect_logs else action, limit=limit
            )
            if result.removal and result.removal["mode"] == "full":
                return result.evidence
            if result.record is None:
                data = result.evidence
                if (
                    data.get("registry_id") != registry
                    or data.get("environment") != database_purpose()
                    or data.get("run_id", name) != name
                ):
                    raise WorkflowError(
                        "No retained evidence verified for this registry.", run_id=name
                    )
            if inspect_logs:
                logs = await inspect_run_evidence(paths, name, action="logs", limit=limit)
                if (logs.record is None) != (result.record is None):
                    raise WorkflowError("Run registration changed. Retry inspection.", run_id=name)
                return logs.evidence
            return result.evidence

    async def report(self, run_id: str) -> dict[str, Any]:
        """Read the retained report, including failure evidence when available."""
        return await self._read(run_id, "report", 50)

    async def logs(self, run_id: str, *, limit: int = 50) -> dict[str, Any]:
        """Read a bounded window of retained diagnostics."""
        return await self._read(run_id, "logs", limit)

    async def show(self, run_id: str) -> dict[str, Any]:
        """Inspect status, attempts and recoverable evidence."""
        return await self._read(run_id, "show", 50)


type ReadAction = Literal[
    "show", "streams", "lineage", "verify", "schema", "head", "timeline", "partitions"
]


@dataclass(frozen=True, slots=True)
class Datasets:
    """Registry discovery and exact opens backed by MarketData."""

    _session: Session = field(repr=False)

    def _catalog(self) -> MarketData:
        paths = self._session.paths
        return MarketData(root=paths.root, data_root=paths.data_root)

    async def find(
        self,
        *,
        exchange: str | None = None,
        market: str | None = None,
        instrument: str | None = None,
        operation: str | None = None,
        data_type: str | None = None,
        search: str | None = None,
        start_ns: int | None = None,
        end_ns: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Browse registered publications without loading Parquet rows."""
        async with self._session.scope():
            return await self._catalog().find_registered(
                testing=self._session.context.testing,
                exchange=exchange,
                market_category=market,
                instrument=instrument,
                operation=operation,
                data_type=data_type,
                search=search,
                start=start_ns,
                end=end_ns,
                limit=limit,
                offset=offset,
            )

    async def timelines(
        self,
        *,
        operation: Literal["normalize", "merge", "convert"] | None = None,
        exchange: str | None = None,
        instrument: str | None = None,
        start_ns: int | None = None,
        end_ns: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Browse observed envelopes and obtain registry-bound timeline references."""
        async with self._session.scope():
            return await browse(
                self._session.paths,
                DatasetRequest(
                    "list",
                    view="timelines",
                    operation=operation,
                    exchange=exchange,
                    instrument=instrument,
                    start=start_ns,
                    end=end_ns,
                    limit=limit,
                    offset=offset,
                ),
            )

    async def inspect(
        self,
        action: ReadAction,
        *,
        publication_id: int | None = None,
        file_id: int | None = None,
        output_ref: str | None = None,
        part: int | None = None,
        timeline_reference: str | None = None,
        checksums: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Inspect one registered object without changing metadata.

        Pass a reference from timelines() for timeline inspection. For converted
        head or schema results, choose a one-based file part from show.
        """
        if action not in {
            "show",
            "streams",
            "lineage",
            "verify",
            "schema",
            "head",
            "timeline",
            "partitions",
        }:
            raise WorkflowError("Choose a read-only dataset inspection.")
        if (
            sum(
                item is not None
                for item in (publication_id, file_id, output_ref, timeline_reference)
            )
            != 1
        ):
            raise WorkflowError("Select exactly one registry identity or timeline reference.")
        if (action == "timeline") != (timeline_reference is not None):
            raise WorkflowError("Timeline inspection requires a timeline reference.")
        if timeline_reference is not None and not timeline_reference:
            raise WorkflowError("Choose a nonempty timeline reference.")
        for identity in (publication_id, file_id):
            if identity is not None and (type(identity) is not int or not 0 < identity < 2**63):
                raise WorkflowError("Choose a positive signed 64-bit registry ID.")
        if output_ref is not None and not re.fullmatch(r"[0-9a-f]{64}", output_ref):
            raise WorkflowError("Use the full lowercase 64-digit indexed output reference.")
        if publication_id is not None and action in {"lineage", "verify"}:
            raise WorkflowError("Use a primary-file ID for publication lineage or verification.")
        if part is not None and (
            output_ref is None
            or action not in {"schema", "head", "verify"}
            or type(part) is not int
            or part < 1
        ):
            raise WorkflowError("Choose a positive converted file part for schema, head or verify.")
        if action in {"schema", "head"} and output_ref is not None and part is None:
            raise WorkflowError("Choose a converted file part from show.")
        async with self._session.scope():
            return await browse(
                self._session.paths,
                DatasetRequest(
                    action,
                    publication_id=publication_id,
                    id=file_id,
                    output_ref=output_ref,
                    part=part,
                    timeline_reference=timeline_reference,
                    checksums=checksums,
                    dry_run=True,
                    limit=limit,
                    offset=offset,
                ),
            )

    async def open(
        self,
        result: Result | None = None,
        *,
        publication_id: int | None = None,
        file_id: int | None = None,
        output_ref: str | None = None,
    ) -> Dataset:
        """Resolve exactly one dataset. A completed conversion takes precedence over its input."""
        async with self._session.scope():
            if result is not None:
                if any(value is not None for value in (publication_id, file_id, output_ref)):
                    raise WorkflowError("Select a result or one exact identity.")
                self._session.check_result(result)
                if len(result.output_refs) == 1:
                    (output_ref,) = result.output_refs
                elif (
                    not result.output_refs
                    and len(result.publication_ids) == 1
                    and not result.stage("convert")
                ):
                    (publication_id,) = result.publication_ids
                else:
                    raise WorkflowError(
                        "Choose one registered publication_id, file_id or indexed output_ref."
                    )
            return await self._catalog().open_registered(
                testing=self._session.context.testing,
                publication_id=publication_id,
                file_id=file_id,
                output_ref=output_ref,
            )


@dataclass(frozen=True, slots=True)
class Profiles:
    """Sampling and registration of normalization profiles for external recordings."""

    _session: Session = field(repr=False)

    async def list(
        self,
        *,
        exchange: str | None = None,
        market: str | None = None,
        instrument_type: str | None = None,
        kind: Literal["trades", "depth"] | None = None,
    ) -> tuple[str, ...]:
        async with self._session.scope():
            entries = await disk(
                profiles.discover,
                self._session.paths,
                exchange=exchange,
                instrument_type=instrument_type,
                market_category=market,
                type=kind,
            )
            return tuple(item["id"] for item in entries)

    async def sample(
        self, path: Path, *, member: str | None = None, header: bool | None = None
    ) -> dict[str, object]:
        """Read representative records, preserving decimal tokens as text."""
        return await disk(sample, path, member, header)

    async def inspect(self, profile: str | Path) -> dict[str, Any]:
        async with self._session.scope():
            path = (
                profiles.installed(self._session.paths, profile)
                if isinstance(profile, str)
                else profile
            )
            return await disk(profiles.inspect, path)

    async def draft(self, profile_id: str, *, from_installed: bool = False) -> Path:
        """Create a new editable draft from a template or an installed profile."""
        async with self._session.scope(write=True):
            return await disk(
                profiles.create_draft if from_installed else profiles.new_draft,
                self._session.paths,
                profile_id,
            )

    async def validate(self, source: Path) -> dict[str, Any]:
        async with self._session.scope():
            return await disk(profiles.validate, self._session.paths, source)

    async def register(
        self, profile_id: str, source: Path, *, expected_sha256: str | None = None
    ) -> dict[str, Any]:
        async with self._session.scope(write=True):
            return await profiles.register(
                self._session.paths, profile_id, source, expected_sha256=expected_sha256
            )


@dataclass(frozen=True, slots=True)
class Catalogue:
    """Declare the identities and specifications used by external recordings."""

    _session: Session = field(repr=False)

    async def preview(self, declaration: Exchange | Instrument | Specification) -> dict[str, Any]:
        async with (
            self._session.scope(),
            database_connection(database_dsn(self._session.paths.root)) as connection,
        ):
            return await catalog.preview_add(connection, declaration)

    async def add(self, declaration: Exchange | Instrument | Specification) -> dict[str, Any]:
        async with (
            self._session.scope(write=True),
            database_connection(database_dsn(self._session.paths.root)) as connection,
        ):
            return await catalog.add(connection, declaration)
