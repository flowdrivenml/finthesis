"""Explicit append-only registration and inspection on a verified Forge connection."""

import hashlib
import json
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from forge.lab.optimization import Selection
from forge.lab.tracking import verify_snapshot
from forge.shared.database.sqlite import AsyncConnection, TupleRow

type Connection = AsyncConnection[TupleRow]


def _encode(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _summary(row: TupleRow) -> dict[str, Any]:
    result, project, run, registered, digest = row[:5]
    return dict(
        result_id=str(result),
        project_id=str(project),
        run_id=str(run),
        registered_at=registered.isoformat(),
        digest=digest,
    )


async def results(
    connection: Connection, project_id: UUID, *, limit: int = 25, offset: int = 0
) -> list[dict[str, Any]]:
    """Page through registered identities. Use detail for the full evidence."""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result page.")
    cursor = await connection.execute(
        """SELECT result_id, project_id, run_id, registered_at, digest FROM research_results
        WHERE project_id = ? ORDER BY registered_at DESC, result_id LIMIT ? OFFSET ?""",
        (project_id, limit, offset),
    )
    return [_summary(row) for row in await cursor.fetchall()]


class _Observation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    status: Literal["observed", "unavailable"]
    completed: int | None
    baseline_digest: str | None


class _Registration(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    registration_version: Literal[1]
    created_ns: int
    snapshot_digest: str
    environment: dict[str, str]
    reproduced_from: UUID | None
    selection: Selection | None
    trial_observation: _Observation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def _decode(record: dict[str, Any], raw: bytes) -> dict[str, Any]:
    if len(raw) > 8 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != record["digest"]:
        raise ValueError("Invalid registered result digest.")
    decoded: object = json.loads(raw)
    if raw != _encode(decoded) or not isinstance(decoded, dict):
        raise ValueError("Expected canonical registered evidence.")
    payload = cast(dict[str, Any], decoded)
    result = payload.copy()
    fields = {k: result.pop(k) for k in _Registration.model_fields if k in result}
    registration = _Registration.model_validate_json(_encode(fields))
    if (
        _encode(registration.model_dump(mode="json")) != _encode(fields)
        or result.get("project_id") != record["project_id"]
        or result.get("run_id") != record["run_id"]
        or str(registration.reproduced_from) == record["result_id"]
        or any(not k.strip() or not v.strip() for k, v in registration.environment.items())
    ):
        raise ValueError("Invalid registration metadata.")
    verify_snapshot(result, registration.created_ns, registration.snapshot_digest)
    selection, observation = registration.selection, registration.trial_observation
    if selection and str(selection.definition.project_id) != record["project_id"]:
        raise ValueError("Mismatched selection project.")
    if observation:
        if selection is None:
            raise ValueError("Observation without selected trial.")
        persistent = selection.definition.storage == "sequential@1"
        expected = (
            (selection.baseline_digest or selection.definition.digest) if persistent else None
        )
        if (
            observation.baseline_digest != expected
            or (observation.completed is not None) != (observation.status == "observed")
            or observation.completed is not None
            and (not persistent or observation.completed < selection.completed)
        ):
            raise ValueError("Inconsistent trial observation.")
    return payload


async def detail(connection: Connection, result_id: UUID) -> dict[str, Any]:
    cursor = await connection.execute(
        """SELECT result_id, project_id, run_id, registered_at, digest, payload
        FROM research_results WHERE result_id = ?""",
        (result_id,),
    )
    row = await cursor.fetchone()
    if row is None:
        raise ValueError("Unknown registered result.")
    record = _summary(row)
    if record["result_id"] != str(result_id):
        raise ValueError("Mismatched result identity.")
    try:
        payload = _decode(record, row[5])
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid registered result evidence.") from exc
    return record | {"payload": payload}


async def compare(connection: Connection, left: UUID, right: UUID) -> dict[str, Any]:
    """Describe compatibility independently of current workspace or optimizer state."""
    before, after = await detail(connection, left), await detail(connection, right)
    a, b = before["payload"], after["payload"]

    def selected(item: dict[str, Any], key: str) -> dict[str, Any]:
        return item["selection"][key] if item["selection"] else {}

    def definition(item: dict[str, Any]) -> dict[str, Any]:
        return selected(item, "definition")

    def metrics(item: dict[str, Any]) -> dict[str, tuple[str, str]]:
        return {key: (value["meaning"], value["unit"]) for key, value in item["metrics"].items()}

    def inputs(item: dict[str, Any]) -> dict[str, Any]:
        fingerprints = {
            key: value
            for key, value in item["evidence_at_preparation"].items()
            if not key.startswith("project/")
        }
        return dict(
            inputs=item["inputs"],
            data=item.get("data"),
            fingerprints=fingerprints,
            study_inputs=definition(item).get("inputs"),
        )

    def changes(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
        # Preserve recorded scalar types and distinguish missing from explicit null.
        return sorted(
            k
            for k in first.keys() | second.keys()
            if k not in first or k not in second or _encode(first[k]) != _encode(second[k])
        )

    comparable = bool(a["inputs"] or a.get("data")) and inputs(a) == inputs(b)
    same_metrics = bool(metrics(a)) and metrics(a) == metrics(b)
    same_method = all(
        definition(a).get(key) == definition(b).get(key)
        for key in ("partitions", "evaluation", "objectives")
    )
    missing = [
        field
        for field in ("environment", "inputs", "metrics")
        if any(not (item[field] or field == "inputs" and item.get("data")) for item in (a, b))
    ]
    if any(
        not any(
            k.startswith(("project/notebooks/", "project/src/"))
            for k in item["evidence_at_preparation"]
        )
        for item in (a, b)
    ):
        missing.append("source")
    if any(
        item["selection"] and item.get("trial_observation", {}).get("completed") is None
        for item in (a, b)
    ):
        missing.append("trial_observation")
    origins = {"left": a["reproduced_from"], "right": b["reproduced_from"]}
    repeated = b["reproduced_from"] == str(left) or a["reproduced_from"] == str(right)
    return dict(
        left=before,
        right=after,
        matching_inputs=comparable,
        matching_metric_definitions=same_metrics,
        matching_evaluation=same_method if definition(a) or definition(b) else None,
        differences={
            "study_definition": changes(definition(a), definition(b)),
            "trial_parameters": changes(
                selected(a, "parameters"),
                selected(b, "parameters"),
            ),
            "trial_constraints": changes(
                selected(a, "constraints"),
                selected(b, "constraints"),
            ),
        }
        | {
            field: changes(a[field], b[field])
            for field in (
                "parameters",
                "metrics",
                "artifacts",
                "environment",
                "evidence_at_preparation",
            )
        },
        missing_evidence=missing,
        reproduced_from=origins,
        directly_related=repeated,
        reproducibility="declared reproduction"
        if repeated
        else ("separate reproduction history" if any(origins.values()) else "interactive"),
        independently_verified=False,
    )
