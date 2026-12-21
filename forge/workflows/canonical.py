"""Canonical schema catalogue, custom profiles and normalization workflows.

Forge owns configuration and registry persistence; the Rust Engine remains
authoritative for schema interpretation, normalization and publication
evidence. Every method here delegates to the canonical services.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from forge.canonical import service, workflow
from forge.shared.errors import FinThesisError
from forge.workflows.models import WorkflowError
from forge.workflows.session import Session


@dataclass(frozen=True, slots=True)
class Schemas:
    """User-defined canonical event schemas, profiles and custom publications."""

    _session: Session = field(repr=False)

    @property
    def _paths(self) -> Any:
        return self._session.paths

    def builtin(self) -> list[dict[str, object]]:
        """Read-only descriptors of the built-in trade and L2 schemas."""
        return [item.as_dict() for item in service.builtin_schemas()]

    def installed(self) -> list[dict[str, object]]:
        """Installed user-defined canonical schemas with Engine fingerprints."""
        try:
            return [item.as_dict() for item in service.installed_schemas(self._paths)]
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    def available(self) -> list[dict[str, object]]:
        """Built-in and installed canonical schemas."""
        return [*self.builtin(), *self.installed()]

    def show(self, reference: str) -> dict[str, Any]:
        """One schema definition, fingerprint and physical columns."""
        try:
            schema_id, version = service.split_reference(reference)
            builtin = service.builtin_schema(schema_id)
            if builtin is not None and version in (None, 1):
                return builtin.as_dict()
            installed = service.find_installed(self._paths, schema_id, version)
            return installed.as_dict(include_definition=True)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    def validate(self, text: str) -> dict[str, Any]:
        """Validate one schema TOML document through the Rust Engine."""
        validation = service.validate_schema_text(self._paths, text)
        return {
            "valid": validation.valid,
            "schema": validation.schema_summary.model_dump()
            if validation.schema_summary is not None
            else None,
            "document": validation.document,
            "issues": [issue.model_dump() for issue in validation.issues],
        }

    async def register(self, text: str) -> dict[str, Any]:
        """Validate and install one canonical schema version, idempotently."""
        async with self._session.scope():
            try:
                return await service.register_schema(self._paths, text)
            except FinThesisError as error:
                raise WorkflowError(str(error)) from error

    def export(self, reference: str) -> str:
        """Return the installed schema document as TOML."""
        try:
            return service.export_schema(self._paths, reference)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    def duplicate(self, reference: str, *, new_id: str, version: int) -> dict[str, Any]:
        """Derive and validate a new schema version from an installed schema."""
        try:
            source = service.find_installed(self._paths, *service.split_reference(reference))
            text = service.duplicate_schema(source.definition, new_id, version)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error
        validation = self.validate(text)
        return {"reference": f"{new_id}@{version}", "definition": text, **validation}

    def profiles(self) -> list[dict[str, Any]]:
        """Installed custom normalization profiles."""
        try:
            return service.installed_profiles(self._paths)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    def validate_profile(self, text: str) -> dict[str, Any]:
        """Compile one custom profile against its installed canonical schema."""
        try:
            return service.validate_custom_profile(self._paths, text)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    def register_profile(self, text: str) -> dict[str, Any]:
        """Validate and install one custom normalization profile."""
        try:
            return service.register_custom_profile(self._paths, text)
        except FinThesisError as error:
            raise WorkflowError(str(error)) from error

    async def recordings(self) -> list[dict[str, Any]]:
        """Registered user-provided recordings."""
        async with self._session.scope():
            return await workflow.recordings(self._paths)

    async def register_recording(
        self,
        *,
        path: str | Path,
        instrument_id: int,
        format: str,
        container: str = "plain",
        member: str | None = None,
        header: bool | None = None,
        delimiter: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Register a user recording stored in the managed raw directory."""
        async with self._session.scope():
            try:
                recording = await workflow.register_recording(
                    self._paths,
                    path=Path(path),
                    instrument_id=instrument_id,
                    format=format,
                    container=container,
                    member=member,
                    header=header,
                    delimiter=delimiter,
                    description=description,
                )
            except FinThesisError as error:
                raise WorkflowError(str(error)) from error
            return recording.as_dict()

    async def prepare(
        self,
        *,
        profile_id: str,
        recording_id: int,
        job_id: int,
        dataset_id: int,
        instrument_namespace: str = "local",
        dataset_name: str | None = None,
        stream_id: str | None = None,
    ) -> dict[str, Any]:
        """Compile and pin a custom canonical job without reading records."""
        async with self._session.scope():
            try:
                return await workflow.prepare_job(
                    self._paths,
                    profile_id=profile_id,
                    recording_id=recording_id,
                    job_id=job_id,
                    dataset_id=dataset_id,
                    instrument_namespace=instrument_namespace,
                    dataset_name=dataset_name,
                    stream_id=stream_id,
                )
            except FinThesisError as error:
                raise WorkflowError(str(error)) from error

    async def execute(self, prepared: dict[str, Any]) -> dict[str, Any]:
        """Execute a prepared job through the Rust Engine and register it."""
        async with self._session.scope():
            try:
                return await workflow.execute_job(self._paths, prepared)
            except FinThesisError as error:
                raise WorkflowError(str(error)) from error

    async def normalize(
        self,
        *,
        profile_id: str,
        recording_id: int,
        job_id: int,
        dataset_id: int,
        instrument_namespace: str = "local",
        dataset_name: str | None = None,
        stream_id: str | None = None,
    ) -> dict[str, Any]:
        """Prepare, execute and register one custom canonical normalization."""
        prepared = await self.prepare(
            profile_id=profile_id,
            recording_id=recording_id,
            job_id=job_id,
            dataset_id=dataset_id,
            instrument_namespace=instrument_namespace,
            dataset_name=dataset_name,
            stream_id=stream_id,
        )
        return await self.execute(prepared)

    async def recover(self, prepared: dict[str, Any]) -> dict[str, Any]:
        """Register a committed publication from retained Engine evidence."""
        async with self._session.scope():
            try:
                return await workflow.recover_registration(self._paths, prepared)
            except FinThesisError as error:
                raise WorkflowError(str(error)) from error

    async def publications(
        self,
        *,
        schema_id: str | None = None,
        schema_version: int | None = None,
        instrument_id: int | None = None,
        profile_id: str | None = None,
        include_files: bool = True,
    ) -> list[dict[str, Any]]:
        """Registered custom canonical publications."""
        async with self._session.scope():
            return await workflow.find_publications(
                self._paths,
                schema_id=schema_id,
                schema_version=schema_version,
                instrument_id=instrument_id,
                profile_id=profile_id,
                include_files=include_files,
            )
