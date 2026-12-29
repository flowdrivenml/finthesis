"""Write a past research result, as FinThesis did before it only read them."""

import asyncio
import hashlib
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

from forge.lab import Research
from forge.lab.optimization import Selection
from forge.lab.tracking import inspect
from forge.lab.tracking.registry import Connection, _encode, detail


def observe_trial(
    project: Research, selection: Selection, *, count_completed: bool = True
) -> dict[str, Any]:
    """Record only what registration can establish from independent local history."""
    if selection.definition.storage != "sequential@1":
        return dict(status="unavailable", completed=None, baseline_digest=None)
    try:
        from forge.lab.optimization.sessions import observe

        return observe(project, selection, count_completed=count_completed)
    except (ImportError, OSError):
        return dict(
            status="unavailable",
            completed=None,
            baseline_digest=selection.baseline_digest or selection.definition.digest,
        )


async def register(
    connection: Connection,
    project: Research,
    run_id: UUID,
    *,
    digest: str,
    environment: Mapping[str, str] | None = None,
    selection: Selection | None = None,
    reproduced_from: UUID | None = None,
) -> dict[str, Any]:
    """The snapshot is already durable. Retries reuse its original evidence."""
    versions = dict(environment or {})
    if any(type(s) is not str or not s.strip() for pair in versions.items() for s in pair):
        raise ValueError("Expected named software versions.")
    project_id = UUID(project.project.id)
    checked = Selection.model_validate(selection) if selection is not None else None
    chosen = None
    if checked is not None:
        if checked.definition.project_id != project_id:
            raise ValueError("Trial belongs to another project.")
        chosen = checked.model_dump(mode="json")
    if reproduced_from is not None:
        previous = await detail(connection, reproduced_from)
        if previous["project_id"] != str(project_id) or previous["run_id"] == str(run_id):
            raise ValueError("Reproduction needs a different run in this project.")
    snapshot = await asyncio.to_thread(inspect, project, run_id)
    if snapshot.manifest["sha256"] != digest:
        raise ValueError("Snapshot digest mismatch.")
    declared = dict(
        **snapshot.manifest["result"],
        registration_version=1,
        snapshot_digest=digest,
        created_ns=snapshot.manifest["created_ns"],
        environment=versions,
        selection=chosen,
        reproduced_from=str(reproduced_from) if reproduced_from else None,
    )

    async def existing() -> dict[str, Any] | None:
        cursor = await connection.execute(
            "SELECT result_id FROM research_results WHERE project_id=? AND run_id=?",
            (project_id, run_id),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        record = await detail(connection, row[0])
        # Only the winning publication owns the registration-time observation.
        expected = declared.copy()
        if checked is not None and "trial_observation" in record["payload"]:
            expected["trial_observation"] = record["payload"]["trial_observation"]
        if hashlib.sha256(_encode(expected)).hexdigest() != record["digest"]:
            raise ValueError("Conflicting immutable registration.")
        return record | {"evidence_changes": list(snapshot.changes)}

    evidence = declared.copy()
    if checked is not None:
        if prior := await existing():
            return prior
        evidence["trial_observation"] = await asyncio.to_thread(observe_trial, project, checked)
    payload = _encode(evidence)
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError("Oversized registration.")
    identity = hashlib.sha256(payload).hexdigest()
    async with connection.transaction():
        await connection.execute(
            "INSERT INTO research_projects(project_id) VALUES (?) ON CONFLICT DO NOTHING",
            (project_id,),
        )
        await connection.execute(
            """INSERT INTO research_results(result_id, project_id, run_id, payload, digest)
            VALUES (?,?,?,?,?) ON CONFLICT (project_id,run_id) DO NOTHING""",
            (uuid4(), project_id, run_id, payload, identity),
        )
        saved = await existing()
        if saved is None:
            raise ValueError("Missing registration.")
    return saved
