"""Bounded, display-only lineage queries for the existing dataset registry."""

from typing import Any

from forge.shared.database.sqlite import AsyncCursor, DictRow

RAW_FIELDS = """links.id,links.sha256,o.venue_code AS exchange,o.filename,
o.scope_json->>'scope_kind' AS scope_kind,o.scope_json->>'scope_identifier' AS scope,
o.start_at,o.end_at"""
RAW_JOINS = """
LEFT JOIN historical_local_archives a ON a.id=links.id
LEFT JOIN historical_raw_objects o ON o.id=a.raw_object_id"""
DATASET_FIELDS = """links.id,d.primary_file,d.data_type,d.operation_details->'memberships' AS 'memberships [JSON_TEXT]'"""


async def contribution_counts(cur: AsyncCursor[DictRow], dataset_id: int) -> dict[str, int]:
    await cur.execute(
        """SELECT
        (SELECT count(*) FROM historical_dataset_raw_inputs WHERE dataset_id=?) AS raw,
        (SELECT count(*) FROM historical_dataset_inputs WHERE dataset_id=?) AS datasets""",
        (dataset_id, dataset_id),
    )
    row = await cur.fetchone()
    assert row is not None
    return row


async def terminal_lineage(
    cur: AsyncCursor[DictRow],
    dataset: dict[str, Any],
    *,
    publication: bool,
    checksums: bool,
    limit: int,
) -> dict[str, Any]:
    dataset_id = dataset["id"]
    publication_id = dataset["publication_id"]
    counts = await contribution_counts(cur, dataset_id)
    await cur.execute(
        """SELECT """
        + RAW_FIELDS
        + """ FROM (
            SELECT local_archive_id AS id,input_sha256 AS sha256 FROM historical_dataset_raw_inputs
            WHERE dataset_id=? ORDER BY local_archive_id LIMIT ?
        ) links """
        + RAW_JOINS
        + " ORDER BY links.id",
        (dataset_id, limit),
    )
    raw = await cur.fetchall()
    await cur.execute(
        """SELECT """
        + DATASET_FIELDS
        + """ FROM (
            SELECT input_dataset_id AS id FROM historical_dataset_inputs
            WHERE dataset_id=? ORDER BY input_dataset_id LIMIT ?
        ) links LEFT JOIN historical_datasets d ON d.id=links.id ORDER BY links.id""",
        (dataset_id, limit),
    )
    parents = await cur.fetchall()
    await cur.execute(
        """SELECT json_array_length(evidence->'selected_raw_inputs') AS raw,
                  json_array_length(evidence->'selected_dataset_inputs') AS datasets
           FROM historical_dataset_publications WHERE id=?""",
        (publication_id,),
    )
    selected = await cur.fetchone()
    result: dict[str, Any] = {
        "file": dataset,
        "counts": counts,
        "raw": raw,
        "parents": parents,
        "selected": selected or {},
        "checksums": checksums,
        "limit": limit,
    }
    if publication:
        await cur.execute(
            """SELECT """
            + RAW_FIELDS
            + """ FROM (
                SELECT (entries.value->>0) AS id,entries.value->>1 AS sha256,entries.key AS ord
                FROM historical_dataset_publications p
                CROSS JOIN json_each(p.evidence->'selected_raw_inputs')
                    AS entries
                WHERE p.id=? ORDER BY ord LIMIT ?
            ) links """
            + RAW_JOINS
            + " ORDER BY links.ord",
            (publication_id, limit),
        )
        result["publication_raw"] = await cur.fetchall()
        await cur.execute(
            """SELECT """
            + DATASET_FIELDS
            + """ FROM (
                SELECT (entries.value) AS id,entries.key AS ord
                FROM historical_dataset_publications p
                CROSS JOIN json_each(p.evidence->'selected_dataset_inputs')
                    AS entries
                WHERE p.id=? ORDER BY ord LIMIT ?
            ) links LEFT JOIN historical_datasets d ON d.id=links.id ORDER BY links.ord""",
            (publication_id, limit),
        )
        result["publication_datasets"] = await cur.fetchall()
    return result
