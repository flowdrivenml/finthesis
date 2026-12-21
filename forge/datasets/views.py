"""Set-based browsing over registry summaries and verified conversion metadata."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any, LiteralString, cast

from forge.datasets import timelines
from forge.datasets.converted import indexed_outputs
from forge.shared.database.connection import database_purpose, registry_id
from forge.shared.database.sqlite import AsyncConnection, TupleRow, dict_row, json_text
from forge.shared.errors import MarketForgeError

if TYPE_CHECKING:
    from forge.datasets.query import DatasetRequest

# Each unit is a registered primary file or an indexed conversion output. Conversion
# membership is known at output scope, not at individual converted file scope.
BASE = """
, units AS MATERIALIZED (
    SELECT CASE WHEN :timeline THEN json_object('integrity',f.summary->'integrity')
                ELSE json_object('id',f.id,
                'operation',f.operation,
                'data_type',f.data_type,
                'storage_path',f.storage_path,
                'primary_file',f.primary_file,
                'file_sha256',f.file_sha256,
                'status',f.status,
                'storage_format',f.storage_format,
                'start_timestamp_ns',f.start_timestamp_ns,
                'end_timestamp_ns',f.end_timestamp_ns,
                'summary',json(f.summary),
                'publication_id',f.publication_id,
                'engine_dataset_id',f.engine_dataset_id,
                'instrument_namespace',f.instrument_namespace,
                'storage_root',f.storage_root,
                'manifest_path',f.manifest_path,
                'manifest_sha256',f.manifest_sha256,
                'engine_job_id',f.engine_job_id,
                'canonical_publication_id',f.canonical_publication_id,
                'supersession_state',f.supersession_state) END AS obj, f.id, f.publication_id, CAST(f.publication_id AS TEXT) AS ref,
           f.engine_dataset_id, f.operation, f.instrument_namespace AS namespace,
           f.status, f.data_type, f.start_timestamp_ns AS lo, f.end_timestamp_ns AS hi,
           CAST(NULL AS TEXT) AS target_quote,
           CASE WHEN f.summary->>'size_bytes' REGEXP '^[0-9]+$'
                THEN (f.summary->>'size_bytes') END AS bytes,
           1 AS file_count,
           CASE WHEN f.summary->>'size_bytes' REGEXP '^[0-9]+$' THEN 0 ELSE 1 END AS unknown_sizes,
           f.summary->'memberships' AS members, f.parent_namespaces,
           f.representation, f.requested
    FROM registered f
    WHERE :inspect OR :status='superseded'
        OR (NOT :timeline AND :status IS NOT NULL)
        OR (f.status <> 'superseded' AND f.canonical_publication_id IS NULL)
    UNION ALL
    SELECT x.value, NULL, NULL, x.value->>'output_ref', x.value->>'engine_dataset_id', 'convert',
           x.value->>'instrument_namespace', x.value->>'status', x.value->>'data_type',
           (x.value->>'start_timestamp_ns'), (x.value->>'end_timestamp_ns'),
           x.value->>'target_quote', (SELECT sum(f.value->>'size_bytes') FROM json_each(x.value,'$.files') f),
           json_array_length(x.value,'$.files'), (SELECT count(*) FROM json_each(x.value,'$.files') f WHERE f.value->>'size_bytes' IS NULL),
           x.value->'$.summary.memberships', NULL, x.value->'representation', NULL
    FROM json_each(:converted) x

), eligible AS MATERIALIZED (
    SELECT * FROM units u WHERE (:operation IS NULL OR operation=:operation)
      AND (:status IS NOT NULL AND status=:status
           OR :status IS NULL AND (:inspect OR status='complete'))
      AND (:publication_id IS NULL OR publication_id=:publication_id)
      AND (:engine_publication IS NULL OR engine_dataset_id=:engine_publication)
      AND (:output_ref IS NULL OR operation='convert' AND ref=:output_ref)
      AND (:target_quote IS NULL OR target_quote=:target_quote)
      AND (:start IS NULL OR hi >= :start)
      AND (:end IS NULL OR lo < :end)
), expanded AS (
    SELECT u.operation,u.ref,u.id,member.value AS m,
           CASE COALESCE(member.value->>'kind', member.value->>'data_type',u.data_type)
               WHEN 'trade' THEN 'trade' WHEN 'trades' THEN 'trade'
               WHEN 'l2' THEN 'l2' WHEN 'depth' THEN 'l2'
               WHEN 'order_book_l2' THEN 'l2' END AS kind,
           COALESCE(member.value->>'observed_start_ns',member.value->>'start_timestamp_ns') AS first_ns,
           COALESCE(member.value->>'observed_end_ns',member.value->>'end_timestamp_ns') AS last_ns
    FROM eligible u CROSS JOIN json_each(CASE WHEN json_type(u.members)='array' THEN u.members ELSE '[]' END) member
), selected AS (
    SELECT u.operation,u.ref,u.id,
           json_group_array(json_set(entry.m,'$.kind',entry.kind)) AS members,
           max(entry.kind='trade') AS trades, max(entry.kind='l2') AS depth
    FROM eligible u JOIN expanded entry ON (entry.operation,entry.ref,entry.id) IS (u.operation,u.ref,u.id)
        WHERE (:exchange IS NULL OR lower(entry.m->>'exchange')=lower(:exchange))
          AND (:instrument IS NULL OR lower(entry.m->>'symbol')=lower(:instrument)
               OR CAST(entry.m->>'instrument_id' AS TEXT)=:instrument)
          AND (:instrument_type IS NULL OR entry.m->>'instrument_type'=:instrument_type)
          AND (:market_category IS NULL OR entry.m->>'market_category'=:market_category)
          AND (:kind IS NULL OR :combined_publication OR entry.kind=:kind
               OR :kind='trade_l2' AND u.data_type='trade_l2')
          AND (:start IS NULL OR entry.last_ns >= :start)
          AND (:end IS NULL OR entry.first_ns < :end)
          AND (u.operation <> 'convert' OR
               (u.lo IS NULL OR entry.last_ns IS NULL OR entry.last_ns >= u.lo)
               AND (u.hi IS NULL OR entry.first_ns IS NULL OR entry.first_ns <= u.hi))
          AND (:pattern IS NULL OR u.ref LIKE :pattern ESCAPE '\\'
               OR u.engine_dataset_id LIKE :pattern ESCAPE '\\' OR CAST(u.id AS TEXT) LIKE :pattern ESCAPE '\\'
               OR entry.m->>'symbol' LIKE :pattern ESCAPE '\\' OR entry.m->>'exchange' LIKE :pattern ESCAPE '\\'
               OR entry.m->>'stream_id' LIKE :pattern ESCAPE '\\' OR u.target_quote LIKE :pattern ESCAPE '\\')
    GROUP BY u.operation,u.ref,u.id
), matched AS MATERIALIZED (
    SELECT u.*, selected.members AS matched_members,
           coalesce(selected.trades,u.data_type IN ('trade','trade_l2')) AS matches_trades,
           coalesce(selected.depth,u.data_type IN ('l2','trade_l2')) AS matches_depth
    FROM eligible u LEFT JOIN selected ON (selected.operation,selected.ref,selected.id) IS (u.operation,u.ref,u.id)
    WHERE selected.members IS NOT NULL OR (
        (json_type(u.members) IS DISTINCT FROM 'array' OR u.members='[]')
        AND :exchange IS NULL AND :instrument IS NULL
        AND :instrument_type IS NULL AND :market_category IS NULL
        AND (:kind IS NULL OR :combined_publication OR :kind=u.data_type)
        AND (:pattern IS NULL OR u.ref LIKE :pattern ESCAPE '\\'
             OR u.engine_dataset_id LIKE :pattern ESCAPE '\\' OR CAST(u.id AS TEXT) LIKE :pattern ESCAPE '\\'
             OR u.target_quote LIKE :pattern ESCAPE '\\')
    )
), output_matches AS (
    SELECT operation,ref,sum(file_count) AS matching_file_count
    FROM matched GROUP BY operation, ref
    HAVING NOT :combined_publication OR max(matches_trades) AND max(matches_depth)
), stage_totals AS (
    SELECT operation,count(*) AS publications,sum(matching_file_count) AS files
    FROM output_matches GROUP BY operation
)
"""

PUBLICATIONS = """
, inventory AS (
    SELECT u.operation,u.ref, min(u.publication_id) AS publication_id,
           min(u.engine_dataset_id) AS engine_dataset_id,min(u.namespace) AS instrument_namespace,
           min(u.target_quote) AS target_quote, min(u.lo) AS start_timestamp_ns,
           max(u.hi) AS end_timestamp_ns, sum(u.bytes) AS known_bytes,
           CASE WHEN sum(u.unknown_sizes)=0 THEN sum(u.bytes) END AS size_bytes,
           sum(u.unknown_sizes) AS unknown_size_files,
           sum(u.file_count) AS file_count,
           CASE WHEN count(DISTINCT u.status)=1 THEN min(u.status) ELSE 'mixed' END AS status,
           CASE WHEN count(DISTINCT coalesce(u.obj->>'$.summary.integrity',u.obj->>'integrity','unknown'))=1
                THEN min(coalesce(u.obj->>'$.summary.integrity',u.obj->>'integrity','unknown'))
                ELSE 'mixed' END AS integrity,
           CASE WHEN max(u.data_type IN ('trade','trade_l2'))
                  AND max(u.data_type IN ('l2','trade_l2')) THEN 'trade_l2'
                WHEN count(DISTINCT u.data_type)=1 THEN min(u.data_type) END AS data_type,
           min(a.matching_file_count) AS matching_file_count,
           count(*) FILTER (WHERE json_type(u.members) IS DISTINCT FROM 'array'
                            OR u.members='[]') AS units_without_membership,
           min(u.obj->>'manifest_path') AS manifest_path,
           min(u.obj->>'manifest_sha256') AS manifest_sha256,
           min(u.obj->>'storage_root') AS storage_root,
           min(u.obj->>'registration') AS registration,
           (json_group_array(u.obj->'engine_job_id')->0) AS engine_job_id,
           min(u.obj->>'verification') AS verification,
           min((u.obj->>'canonical_publication_id')) AS canonical_publication_id,
           min(u.obj->>'supersession_state') AS supersession_state
    FROM units u JOIN output_matches a USING(operation,ref)
    GROUP BY u.operation,u.ref
), selected_page AS (
    SELECT *, row_number() OVER (ORDER BY {order}) AS position
    FROM inventory ORDER BY {order} LIMIT :limit OFFSET :offset
), page AS (
    SELECT p.*, CASE WHEN p.operation='convert' THEN p.ref END AS output_ref,
           (SELECT json_group_array(DISTINCT json(member.value) ORDER BY member.value) FROM units u
                CROSS JOIN json_each(CASE WHEN json_type(u.members)='array'
                    THEN u.members ELSE '[]' END) member
                WHERE (u.operation,u.ref)=(p.operation,p.ref)) AS memberships,
           (SELECT json_group_array(DISTINCT json(member.value) ORDER BY member.value) FROM matched m
                CROSS JOIN json_each(m.matched_members) member
                WHERE (m.operation,m.ref)=(p.operation,p.ref)) AS matching_memberships
    FROM selected_page p
)
"""

FILES = """
, inventory AS (
    SELECT m.id,m.operation,m.ref,m.publication_id,m.obj,m.target_quote,m.lo AS start_timestamp_ns,m.hi AS end_timestamp_ns,
           m.bytes AS size_bytes,m.matched_members AS matching_memberships,NULL AS part
    FROM matched m WHERE m.id IS NOT NULL
    UNION ALL
    SELECT NULL,m.operation,m.ref,NULL,
           json_set(json_remove(m.obj,'$.files'),'$.size_bytes',f.value->'size_bytes','$.rows',f.value->'rows',
               '$.part',f.value->'part','$.storage_path',f.value->'storage_path','$.primary_file',f.value->'path',
               '$.start_timestamp_ns',NULL,'$.end_timestamp_ns',NULL),
           m.target_quote,NULL,NULL,(f.value->>'size_bytes'),m.matched_members,(f.value->>'part')
    FROM matched m CROSS JOIN json_each(m.obj->'files') f
    WHERE m.operation='convert'
), page AS (
    SELECT *, row_number() OVER (ORDER BY {order}) AS position
    FROM inventory ORDER BY {order} LIMIT :limit OFFSET :offset
)
"""

OBSERVATIONS = """
, observations AS (
    SELECT u.operation,u.ref,u.id,u.publication_id,u.engine_dataset_id,u.status,
           coalesce(u.obj->>'$.summary.integrity',u.obj->>'integrity','unknown') AS integrity,
           u.requested,u.representation,m.value->>'stream_id' AS stream_id,CASE WHEN u.operation='merge' THEN u.parent_namespaces->>(m.value->>'source_publication_id')
                ELSE u.namespace END AS instrument_namespace,
           CASE WHEN u.operation='merge' AND
                u.parent_namespaces->>(m.value->>'source_publication_id') IS NULL
                THEN u.ref END AS unresolved_namespace_output,
           u.target_quote,
           CASE WHEN u.operation='convert' THEN u.ref END AS variant,
           m.value->>'exchange' AS exchange,m.value->>'symbol' AS symbol,m.value->>'instrument_id' AS instrument_id,
           m.value->>'instrument_type' AS instrument_type,m.value->>'market_category' AS market_category,
           m.value->>'kind' AS data_type,
           CASE WHEN u.operation='convert'
                THEN CASE WHEN coalesce(m.value->>'observed_start_ns',m.value->>'start_timestamp_ns') IS NOT NULL THEN max(coalesce(m.value->>'observed_start_ns',m.value->>'start_timestamp_ns'),u.lo) END
                ELSE coalesce(m.value->>'observed_start_ns',m.value->>'start_timestamp_ns') END AS lo,
           CASE WHEN u.operation='convert'
                THEN CASE WHEN coalesce(m.value->>'observed_end_ns',m.value->>'end_timestamp_ns') IS NOT NULL THEN min(coalesce(m.value->>'observed_end_ns',m.value->>'end_timestamp_ns'),u.hi) END
                ELSE coalesce(m.value->>'observed_end_ns',m.value->>'end_timestamp_ns') END AS hi
    FROM matched u CROSS JOIN json_each(u.matched_members) m

    WHERE m.value->>'kind' IS NOT NULL AND m.value->>'instrument_id' IS NOT NULL
)
"""

COVERAGE = """
, inventory AS (
    SELECT operation,instrument_namespace,unresolved_namespace_output,target_quote,variant,
           exchange,instrument_id,max(symbol) AS symbol,instrument_type,market_category,data_type,
           min(lo) AS start_timestamp_ns,max(hi) AS end_timestamp_ns,
           count(DISTINCT id) AS supporting_files,count(DISTINCT ref) AS supporting_outputs
    FROM observations GROUP BY operation,instrument_namespace,unresolved_namespace_output,target_quote,variant,
        exchange,instrument_id,instrument_type,market_category,data_type
), page AS (
    SELECT *, row_number() OVER (ORDER BY {order}) AS position
    FROM inventory ORDER BY {order}
        LIMIT :limit OFFSET :offset
)
"""


async def page(
    connection: AsyncConnection[TupleRow],
    args: DatasetRequest,
    *,
    inspect: bool = False,
    timeline_ref: timelines.TimelineReference | None = None,
) -> dict[str, Any]:
    from forge.datasets.query import COLUMNS, DATA_TYPES
    from forge.datasets.sorting import VIEWS

    view = args.view or "publications"
    order = VIEWS[view].resolve(args.sort, args.order).sql()
    is_timeline = view == "timelines"
    registry = await registry_id(connection) if is_timeline else ""
    if timeline_ref and timeline_ref.registry != registry:
        raise MarketForgeError("This timeline reference belongs to a different registry.")
    include_converted = (
        args.operation in {None, "convert"}
        and args.publication_id is None
        and not args.publication
        and not args.engine_publication
    )
    converted, capability, unavailable = (
        await indexed_outputs(connection, args.output_ref)
        if include_converted and (timeline_ref is None or timeline_ref.output is not None)
        else ([], "outside_filter", [])
    )
    fragments: dict[str, LiteralString] = {
        "timelines": OBSERVATIONS + timelines.SEGMENTS,
        "coverage": OBSERVATIONS + COVERAGE,
        "files": FILES,
        "publications": PUBLICATIONS,
    }
    page_object = {
        "files": """json_object('obj',json(p.obj),
                'matching_memberships',json(p.matching_memberships))""",
        "publications": """json_object('operation',p.operation,
                'ref',p.ref,
                'publication_id',p.publication_id,
                'engine_dataset_id',p.engine_dataset_id,
                'instrument_namespace',p.instrument_namespace,
                'target_quote',p.target_quote,
                'start_timestamp_ns',p.start_timestamp_ns,
                'end_timestamp_ns',p.end_timestamp_ns,
                'known_bytes',p.known_bytes,
                'size_bytes',p.size_bytes,
                'unknown_size_files',p.unknown_size_files,
                'file_count',p.file_count,
                'status',p.status,
                'integrity',p.integrity,
                'data_type',p.data_type,
                'matching_file_count',p.matching_file_count,
                'units_without_membership',p.units_without_membership,
                'manifest_path',p.manifest_path,
                'manifest_sha256',p.manifest_sha256,
                'storage_root',p.storage_root,
                'registration',p.registration,
                'engine_job_id',json(p.engine_job_id),
                'verification',p.verification,
                'canonical_publication_id',p.canonical_publication_id,
                'supersession_state',p.supersession_state,
                'output_ref',p.output_ref,
                'memberships',json(p.memberships),
                'matching_memberships',json(p.matching_memberships))""",
        "coverage": """json_object('operation',p.operation,
                'instrument_namespace',p.instrument_namespace,
                'unresolved_namespace_output',p.unresolved_namespace_output,
                'target_quote',p.target_quote,
                'variant',p.variant,
                'exchange',p.exchange,
                'instrument_id',p.instrument_id,
                'symbol',p.symbol,
                'instrument_type',p.instrument_type,
                'market_category',p.market_category,
                'data_type',p.data_type,
                'start_timestamp_ns',p.start_timestamp_ns,
                'end_timestamp_ns',p.end_timestamp_ns,
                'supporting_files',p.supporting_files,
                'supporting_outputs',p.supporting_outputs)""",
        "timelines": """json_object('identity',json(p.identity),
                'segment',p.segment,
                'symbol',p.symbol,
                'start_timestamp_ns',p.start_timestamp_ns,
                'end_timestamp_ns',p.end_timestamp_ns,
                'publication_count',p.publication_count,
                'watermark',p.watermark,
                'matching_primary_files',p.matching_primary_files,
                'status',p.status,
                'integrity',p.integrity,
                'selected',p.selected,
                'prior_observed_end_ns',p.prior_observed_end_ns,
                'operation',p.operation,
                'exchange',p.exchange,
                'instrument_id',p.instrument_id,
                'publications',json(p.publications),
                'identity_key',p.identity_key)""",
    }[view]
    fragment = fragments[view].replace("{order}", order)
    pattern = (
        "%" + args.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        if args.search
        else None
    )
    thin_columns: LiteralString = (
        "d.id,d.operation,d.data_type,d.status,d.start_timestamp_ns,d.end_timestamp_ns,"
        "json_object('integrity',d.operation_details->'integrity',"
        "'memberships',d.operation_details->'memberships') AS summary,"
        "p.id AS publication_id,p.engine_dataset_id,p.instrument_namespace,"
        "NULL AS storage_path,NULL AS primary_file,NULL AS file_sha256,NULL AS storage_format,"
        "NULL AS storage_root,NULL AS manifest_path,NULL AS manifest_sha256,NULL AS engine_job_id"
    )
    statistics: LiteralString = (
        """, (SELECT json_object('identities',t.identities,
                'observed_segments',t.observed_segments,
                'unknown_segments',t.unknown_segments,
                'multi_publication_segments',t.multi_publication_segments,
                'observed_separations',t.observed_separations) FROM timeline_totals t) AS 'timeline_counts [JSON_TEXT]',"""
        " (SELECT count(*) FROM contributing_outputs) AS matching_publications,"
        " (SELECT json_group_object(operation,n) FROM (SELECT operation,count(*) n"
        " FROM contributing_outputs GROUP BY operation) s) AS 'timeline_stages [JSON_TEXT]'"
        if is_timeline
        else ""
    )
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            "WITH registered AS (SELECT "
            + (thin_columns if is_timeline else COLUMNS)
            + """,
                                 (
                    SELECT json_group_object(parent.value->>'engine_id',parent.value->>'namespace') AS items
                    FROM json_each(CASE WHEN d.operation='merge'
                        AND json_type(p.evidence->'merge_inputs')='array'
                        THEN p.evidence->'merge_inputs' ELSE '[]' END) parent
                    WHERE parent.value->>'engine_id' IS NOT NULL
                ) AS parent_namespaces,
                CASE WHEN :timeline THEN json_array(
                    p.evidence->>'$.manifest.protocol_version',
                    p.evidence->>'$.manifest.physical_schema_version',
                    p.evidence->>'$.manifest.timeline_ordering',
                    p.evidence->>'$.manifest.processing_quality.timestamp_ordering'
                ) END AS representation,
                CASE WHEN :timeline AND d.operation='merge'
                     THEN p.evidence->'$.manifest.time_range' END AS requested,
                supersession.canonical_id AS canonical_publication_id,
                supersession.state AS supersession_state
                FROM historical_datasets d JOIN historical_dataset_publications p
                ON d.publication_id=p.id
                LEFT JOIN historical_publication_supersessions supersession
                    ON supersession.publication_id=p.id

                WHERE d.primary_file IS NOT NULL
                  AND (:operation IS NULL OR d.operation=:operation)
                  AND (:publication_id IS NULL OR p.id=:publication_id)
                  AND (:engine_publication IS NULL OR p.engine_dataset_id=:engine_publication)
                  AND :output_ref IS NULL AND :target_quote IS NULL
                  AND (:watermark IS NULL OR p.id<=:watermark)
            )"""
            + BASE
            + fragment
            + """
            SELECT (SELECT count(*) FROM inventory) AS total,
                   (SELECT json_group_array("""
            + page_object
            + """ ORDER BY position) FROM page p) AS 'items [JSON_TEXT]',
                   (SELECT json_group_object(operation,json_object('publications',s.publications,'files',s.files)) FROM stage_totals s)
                       AS 'stages [JSON_TEXT]'
            """
            + statistics,
            {
                **asdict(args),
                "inspect": inspect,
                "converted": json_text(
                    [{k: v for k, v in item.items() if k != "indexed_result"} for item in converted]
                ),
                "kind": DATA_TYPES.get(args.data_type or ""),
                "combined_publication": view == "publications"
                and DATA_TYPES.get(args.data_type or "") == "trade_l2",
                "publication_id": None if is_timeline else args.publication_id,
                "engine_publication": None
                if is_timeline
                else args.engine_publication or args.publication,
                "timeline": is_timeline,
                "timeline_publication": args.publication_id,
                "timeline_engine": args.engine_publication or args.publication,
                "timeline_identity": timeline_ref.identity if timeline_ref else None,
                "timeline_lo": timeline_ref.lo if timeline_ref else None,
                "timeline_hi": timeline_ref.hi if timeline_ref else None,
                "watermark": timeline_ref.watermark if timeline_ref else None,
                "pattern": pattern,
            },
        )
        row = await cursor.fetchone()
    assert row is not None
    items: list[dict[str, Any]] = row["items"] or []
    if view == "files":
        items = [
            {
                **{
                    k: v
                    for k, v in cast(dict[str, Any], entry["obj"]).items()
                    if k != "parent_namespaces"
                },
                "matching_memberships": entry["matching_memberships"] or [],
            }
            for entry in items
        ]
    if is_timeline:
        for entry in items:
            fingerprint = timelines.publication_fingerprint(entry["publications"])
            if timeline_ref and timeline_ref.fingerprint != fingerprint:
                raise MarketForgeError(
                    "Timeline membership changed. Browse the current timelines for a new reference."
                )
            entry.update(zip(timelines.IDENTITY_FIELDS, entry.pop("identity"), strict=True))
            entry["coverage"] = (
                "unknown"
                if entry["segment"] == 0
                else "source_observed_extent"
                if entry["operation"] == "convert"
                else "observed_extent"
            )
            prior = entry.get("prior_observed_end_ns")
            start = entry["start_timestamp_ns"]
            entry["observed_separation"] = (
                {"after_ns": prior, "before_ns": start, "coverage": "unknown"}
                if prior is not None and start is not None and prior < start
                else None
            )
            entry["timeline_reference"] = (
                timeline_ref
                or timelines.TimelineReference(
                    registry,
                    entry["operation"],
                    entry["identity_key"],
                    entry["watermark"],
                    entry["start_timestamp_ns"],
                    entry["end_timestamp_ns"],
                    fingerprint,
                    args.status,
                    args.start,
                    args.end,
                    args.search,
                    entry["variant"],
                    [
                        args.exchange,
                        args.instrument,
                        args.instrument_type,
                        args.market_category,
                        args.data_type,
                    ],
                )
            ).encode()
        if timeline_ref and not items:
            raise MarketForgeError(
                "Timeline evidence is no longer selectable. Browse the current timelines for a new reference."
            )
    key = {
        "files": "datasets",
        "coverage": "coverage",
        "publications": "publications",
        "timelines": "timelines",
    }[view]
    return {
        "schema_version": 1,
        "view": view,
        "environment": database_purpose(),
        key: items,
        **(
            {
                "timeline_counts": row["timeline_counts"],
                "matching_publications": row["matching_publications"],
                "stage_publications": row["timeline_stages"] or {},
            }
            if is_timeline
            else {}
        ),
        "total": row["total"],
        "stages": row["stages"] or {},
        "limit": args.limit,
        "offset": args.offset,
        "has_more": args.offset + len(items) < row["total"],
        "conversion_index": capability,
        "unavailable_conversion_outputs": unavailable,
        "interval_semantics": "Recorded UTC bounds are inclusive. The filter end is exclusive. Continuity is unknown.",
    }
