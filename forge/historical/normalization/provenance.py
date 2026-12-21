"""Small references to the exact historical evidence used by a batch."""

from collections import defaultdict
from typing import Any

from forge.shared.database.sqlite import AsyncConnection, TupleRow, dict_row


async def specifications(
    c: AsyncConnection[TupleRow], requests: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Bind immutable IDs and fingerprints without changing pin hashes or Engine tasks."""
    inputs: dict[tuple[int, str], set[str]] = defaultdict(set)
    for request in requests:
        for selected in request["selected_archives"]:
            resolution = selected["identity_resolution"]
            stream = selected["stream_id"]
            if entry := resolution.get("specification_evidence"):
                inputs[entry["evidence_id"], entry["fingerprint"]].add(stream)
            for entry in resolution.get("specifications", []):
                inputs[entry["evidence_id"], entry["fingerprint"]].add(stream)
            if resolution.get("method") == "immutable_registration_binding":
                binding = selected["registered_input"]["provenance"]["binding"]
                inputs[
                    binding["specification_evidence_id"], binding["specification_fingerprint"]
                ].add(stream)
    if not inputs:
        return []
    async with c.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            """SELECT s.id AS evidence_id,s.fingerprint,s.namespace,s.instrument_id,a.identity_key,
                   s.evidence_kind AS kind,s.policy_version,s.source_observed_at,
                   s.definition->>'reference_instrument' AS reference_instrument,
                   s.definition->>'valid_from' AS valid_from,s.definition->>'valid_to' AS valid_to
            FROM historical_specification_evidence s JOIN historical_instrument_authority a
              ON a.namespace=s.namespace AND a.instrument_id=s.instrument_id
            WHERE s.id IN (SELECT value FROM json_each(?))
            ORDER BY a.identity_key,s.id""",
            (sorted({key[0] for key in inputs}),),
        )
        return [
            {**row, "stream_ids": sorted(streams)}
            for row in await cursor.fetchall()
            if (streams := inputs.get((row["evidence_id"], row["fingerprint"])))
        ]


def record_job_inputs(evidence: dict[str, Any], receipt: dict[str, Any]) -> None:
    """Retain the specifications for this publication, including registration recovery."""
    if "source_archive_ids" in receipt:
        evidence["expected_archive_ids"] = {
            name: receipt["source_archive_ids"][name] for name in evidence["raw_sha256"]
        }
    if not receipt.get("specifications"):
        return
    streams = {task["stream_id"] for task in evidence["resolved_job"]["tasks"]}
    evidence["specifications"] = [
        {**entry, "stream_ids": selected}
        for entry in receipt["specifications"]
        if (selected := sorted(streams.intersection(entry["stream_ids"])))
    ]
