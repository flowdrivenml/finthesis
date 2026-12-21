"""Typed models for declarative canonical event schemas and their validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SchemaIssue(BaseModel):
    """One actionable schema or normalization-plan diagnostic from the Engine."""

    model_config = ConfigDict(extra="ignore")

    code: str
    field: str | None = None
    message: str

    def render(self) -> str:
        if self.field:
            return f"{self.field}: {self.message} ({self.code})"
        return f"{self.message} ({self.code})"


class SchemaField(BaseModel):
    """One validated payload field of a canonical schema."""

    model_config = ConfigDict(extra="ignore")

    name: str
    type: str
    column_type: str
    nullable: bool = False
    unit: str | None = None
    description: str | None = None
    values: list[str] | None = None
    minimum: str | None = None
    maximum: str | None = None
    positive: bool = False
    non_negative: bool = False
    finite: bool = True
    default: Any = None


class SchemaColumn(BaseModel):
    """One physical Arrow column of the published canonical event."""

    model_config = ConfigDict(extra="ignore")

    name: str
    type: str
    nullable: bool
    envelope: bool = False


class SchemaSummary(BaseModel):
    """Validated canonical schema identity, fields and physical columns."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    version: int
    reference: str
    description: str | None = None
    fingerprint: str
    field_count: int
    fields: list[SchemaField] = []
    columns: list[SchemaColumn] = []


class SchemaValidation(BaseModel):
    """Authoritative Engine response for a canonical schema document."""

    model_config = ConfigDict(extra="ignore")

    valid: bool
    schema_summary: SchemaSummary | None = Field(default=None, alias="schema")
    document: dict[str, Any] | None = None
    issues: list[SchemaIssue] = []
    schema_id: str | None = None

    def require_valid(self, subject: str) -> SchemaSummary:
        if not self.valid or self.schema_summary is None:
            details = "; ".join(issue.render() for issue in self.issues) or "unknown error"
            raise ValueError(f"{subject} is invalid: {details}")
        return self.schema_summary


@dataclass(frozen=True, slots=True)
class BuiltinSchema:
    """Read-only descriptor of a built-in canonical event schema."""

    id: str
    version: int
    description: str
    fields: tuple[dict[str, object], ...]
    columns: tuple[dict[str, object], ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "version": self.version,
            "reference": f"{self.id}@{self.version}",
            "description": self.description,
            "builtin": True,
            "editable": False,
            "fields": [dict(field) for field in self.fields],
            "columns": [dict(column) for column in self.columns],
        }


@dataclass(frozen=True, slots=True)
class InstalledSchema:
    """A user-defined schema installed in the local catalogue."""

    id: str
    version: int
    fingerprint: str
    description: str | None
    location: str
    definition_sha256: str
    summary: SchemaSummary
    document: dict[str, Any]
    definition: str = field(repr=False)

    def as_dict(self, *, include_definition: bool = False) -> dict[str, object]:
        value: dict[str, object] = {
            "id": self.id,
            "version": self.version,
            "reference": f"{self.id}@{self.version}",
            "description": self.description,
            "fingerprint": self.fingerprint,
            "location": self.location,
            "definition_sha256": self.definition_sha256,
            "builtin": False,
            "editable": True,
            "field_count": self.summary.field_count,
            "schema": self.summary.model_dump(),
        }
        if include_definition:
            value["definition"] = self.definition
        return value
