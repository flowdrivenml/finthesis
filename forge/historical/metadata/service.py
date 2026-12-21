"""Idempotent metadata enrichment from retained SQLite evidence and raw identities."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from forge.historical.archives.storage.files import disk
from forge.historical.metadata.discovery import discover
from forge.historical.metadata.policy import (
    NAMESPACE,
    POLICY_VERSION,
    evidence_fingerprint,
    fingerprint,
    identity_key,
    infer,
    native_family,
    option_identity,
    reference_family,
    select_evidence,
    valid_spec,
)
from forge.historical.metadata.repository import (
    bulk,
    ensure_authority,
    ensure_families,
    load_evidence,
    serial,
)
from forge.historical.metadata.repository import covers as covers
from forge.historical.metadata.scope import EnrichmentScope, Record, archives, records, request
from forge.historical.metadata.scope import catalogue as selected_catalogue
from forge.historical.metadata.scope import references as dependencies
from forge.historical.normalization.service import write_job
from forge.historical.profiles.service import validate_catalogue
from forge.shared.database.connection import database_connection, database_purpose
from forge.shared.database.sqlite import AsyncConnection, TupleRow, json_text
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


async def enrich(
    c: AsyncConnection[TupleRow],
    paths: ProjectPaths,
    *,
    discover_archives: bool = True,
    scope: EnrichmentScope | None = None,
    profile_root: Path | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    run_id = "metadata-enrichment-" + uuid4().hex
    operation = paths.runs_dir / run_id
    operation.mkdir(parents=True, exist_ok=False)
    raw = await archives(c, paths, scope)
    requested = {request(r) for r in raw}
    catalogue = await selected_catalogue(c, requested if scope is not None else None)
    dependency_rows = await dependencies(c, catalogue, requested) if scope is not None else []
    identities = await ensure_authority(c, catalogue)
    evidence = await load_evidence(c, list(identities.values()))
    by_key = {identity_key(row): row for row in catalogue}

    # Never extend one instrument's inferred applicability with another's dates.
    intervals: dict[str, tuple[datetime, datetime]] = {}
    for archive in raw:
        lo, hi = archive["start_at"], archive["end_at"]
        if lo is None or hi is None:
            continue
        exchange, kind, market, mode, symbol = request(archive)
        if (exchange, kind) == ("bitget", "spot") and "/" in symbol:
            symbol = symbol.upper()
        name = "/".join((exchange, kind, market, symbol))
        previous = intervals.get(name, (lo, hi))
        intervals[name] = (min(lo, previous[0]), max(hi, previous[1]))

    def interval(row: Record) -> tuple[datetime | None, datetime | None]:
        key = identity_key(row)
        if key in intervals:
            return intervals[key]
        if row["exchange"] == "bitget" and row["instrument_type"] == "spot":
            pair = f"{row['base_asset']}/{row['quote_asset']}".upper()
            return intervals.get("/".join(("bitget", "spot", "spot", pair)), (None, None))
        family = native_family(row)
        if family:
            return intervals.get(
                "/".join((row["exchange"], row["instrument_type"], row["market_category"], family)),
                (None, None),
            )
        return None, None

    def bounds(row: Record) -> tuple[str | None, str | None]:
        start, end = interval(row)
        if start is None or end is None:
            return None, None
        return start.astimezone(UTC).isoformat(), end.astimezone(UTC).isoformat()

    def reference_key(row: Record) -> tuple[Any, ...]:
        return tuple(
            row.get(k)
            for k in (
                "exchange",
                "instrument_type",
                "market_category",
                "base_asset",
                "quote_asset",
                "settlement_asset",
            )
        )

    references: dict[tuple[Any, ...], list[Record]] = defaultdict(list)
    for row in catalogue + dependency_rows:
        if (
            row.get("base_asset") == "BTC"
            and row["instrument_type"] in {"future", "option"}
            and not valid_spec(row)
        ):
            references[reference_key(row)].append(row)

    def resolve(row: dict[str, Any]) -> dict[str, Any]:
        start, end = interval(row)
        explicit = [
            e
            for e in evidence.get(identities.get(identity_key(row), -1), [])
            if e.get("evidence_kind") in {"historically_verified", "historical_declaration"}
            and covers(e, start, end)
        ]
        try:
            selected = select_evidence(explicit)
        except ValueError as error:
            return {
                "inference_method": "unresolved",
                "missing_fields": ["unambiguous_historical_evidence"],
                "reason": str(error),
            }
        if selected:
            return {**selected["definition"], "inference_method": selected["evidence_kind"]}
        inferred = infer(row, references.get(reference_key(row), []), *bounds(row))
        # A previously inferred revision can cover a smaller request. Reuse
        # only when the same policy and source facts still justify it.
        retained = select_evidence(
            [e for e in evidence.get(identities[identity_key(row)], []) if covers(e, start, end)]
        )
        if retained and not valid_spec(retained["definition"]):
            if inferred["inference_method"] == "unresolved":
                return retained["definition"]
            prior = retained["definition"]
            prior_bounds = {
                k: prior.get(k)
                for k in (
                    "assumed_applicable_from",
                    "assumed_applicable_to",
                    "valid_from",
                    "valid_to",
                )
            }
            if evidence_fingerprint({**inferred, **prior_bounds}) == retained["fingerprint"]:
                return prior
        return inferred

    resolutions = {key: resolve(row) for key, row in by_key.items()}
    families: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in catalogue:
        family = native_family(row)
        if family:
            families[
                (row["exchange"], row["instrument_type"], row["market_category"], family)
            ].append(row)
    family_archives = [r for r in raw if r["scope_kind"] == "family"]
    for exchange, kind, market, mode, symbol in requested:
        if mode == "family":
            families.setdefault((exchange, kind, market, symbol), [])
    family_ids = await ensure_families(c, sorted(families))
    profile_map: dict[str, Any] = {}
    if discover_archives and family_archives:
        validated = await disk(
            validate_catalogue,
            paths,
            profile_root or paths.engine_config_dir / "normalize",
            executable,
        )
        profile_map = {p["id"]: p for p in validated["profiles"]}

    def profile_id_for(archive: Record) -> str:
        return ".".join(
            (*request(archive)[:3], "trades" if archive["data_type"] == "trades" else "depth")
        )

    cache_keys = [
        (r["id"], r["sha256"], profile_map[profile_id_for(r)]["fingerprint"])
        for r in family_archives
        if profile_id_for(r) in profile_map
    ]
    cached = (
        {
            r["local_archive_id"]: r["definition"]
            for r in await records(
                c,
                """SELECT a.local_archive_id,a.definition FROM json_each(?) k
            CROSS JOIN historical_archive_identity_evidence a
            WHERE a.local_archive_id=k.value->>0 AND a.input_sha256=k.value->>1
              AND a.profile_fingerprint=k.value->>2 AND a.policy_version=?""",
                (cache_keys, POLICY_VERSION),
            )
        }
        if cache_keys
        else {}
    )
    new_discoveries: list[Record] = []
    discoveries: dict[int, dict[str, Any]] = {}
    blockers: list[dict[str, Any]] = []
    decoded = 0
    reused = 0
    discovered_targets: list[Record] = []
    for row in raw:
        if row.get("start_at") is None or row.get("end_at") is None:
            blockers.append({"local_id": row["id"], "missing_fields": ["declared_raw_interval"]})
            continue
        if row["scope_kind"] != "family":
            continue
        key = (
            row["exchange"],
            row["instrument_type"],
            row["market_category"],
            row["scope_identifier"],
        )
        profile_id = profile_id_for(row)
        profile = profile_map.get(profile_id)
        if not profile:
            blockers.append(
                {
                    "local_id": row["id"],
                    "missing_fields": ["supported_engine_profile"],
                    "profile_id": profile_id,
                }
            )
            continue
        members = families[key]
        result: dict[str, Any]
        try:
            if row["id"] in cached:
                result = cached[row["id"]]
                reused += 1
            elif row["instrument_type"] == "perpetual":
                # Production adapter validates this exact source identity convention.
                names = [
                    member["symbol"]
                    for member in members
                    if str(row.get("filename", "")).startswith(member["symbol"] + "-")
                ]
                if len(names) != 1:
                    raise FinThesisError(
                        "Perpetual family source lacks an unambiguous native archive identity."
                    )
                result = {
                    "symbols": names,
                    "method": "archive_derived",
                    "archive_population_complete": False,
                    "historical_family_complete": False,
                    "source": "validated exchange archive identity metadata",
                    "normalization_executed": False,
                }
            elif row["instrument_type"] == "future":
                candidates = [
                    m
                    for m in members
                    if resolutions[identity_key(m)].get("inference_method") != "unresolved"
                ]
                if not candidates:
                    raise FinThesisError(
                        "No compatible current BTC family reference specification."
                    )
                candidates.sort(
                    key=lambda m: (-int(m.get("observation_order") or 0), identity_key(m))
                )
                ref = {**candidates[0], **resolutions[identity_key(candidates[0])]}
                result = await disk(
                    discover, paths, row, ref, family_ids[key], operation, profile_root, executable
                )
                decoded += 1
            else:
                raise FinThesisError(
                    "Option family metadata is supported, but archive identity discovery requires a compatible installed Rust option profile and contract."
                )
            if row["id"] not in cached:
                new_discoveries.append(
                    {
                        "id": row["id"],
                        "sha256": row["sha256"],
                        "profile": profile["fingerprint"],
                        "policy": POLICY_VERSION,
                        "definition": result,
                    }
                )
            discoveries[row["id"]] = result
            for symbol in result["symbols"]:
                target_key = "/".join((*key[:3], symbol))
                if target_key not in by_key:
                    native = reference_family(
                        {"exchange": key[0], "instrument_type": key[1], "symbol": symbol}
                    )
                    asset_fields = ("base_asset", "quote_asset", "settlement_asset")
                    semantics = {
                        tuple(member.get(field) for field in asset_fields)
                        for member in members
                        if native is not None
                        and reference_family(member) == native
                        and not valid_spec(member)
                    }
                    # Identity is observed even when the economic metadata is
                    # ambiguous or lacks compatible reference observations.
                    assets = (
                        dict(zip(asset_fields, next(iter(semantics)), strict=True))
                        if len(semantics) == 1
                        else {}
                    )
                    target: dict[str, Any] = {
                        "id": None,
                        "exchange": key[0],
                        "instrument_type": key[1],
                        "market_category": key[2],
                        "symbol": symbol,
                        **assets,
                        "quantity_type": None,
                        "tick_size": None,
                        "contract_value": None,
                        "contract_value_asset": None,
                        "raw": {},
                        "identity_origin": "archive_derived",
                    }
                    by_key[target_key] = target
                    discovered_targets.append(target)
        except (FinThesisError, ValueError, OSError) as error:
            blockers.append({"local_id": row["id"], "reason": str(error)})
    await bulk(
        c,
        """INSERT INTO historical_archive_identity_evidence
        (local_archive_id,input_sha256,profile_fingerprint,policy_version,definition)
        SELECT value->>'id',value->>'sha256',value->>'profile',value->>'policy',value->>'definition'
        FROM json_each(?) WHERE true ON CONFLICT DO NOTHING""",
        new_discoveries,
    )
    if discovered_targets:
        added = await ensure_authority(c, discovered_targets)
        identities.update(added)
        evidence.update(await load_evidence(c, list(added.values())))
        resolutions.update({identity_key(t): resolve(t) for t in discovered_targets})
    spec_rows: list[dict[str, Any]] = []
    for key, definition in resolutions.items():
        method = definition.get("inference_method")
        if method not in {"catalogue_inferred", "reference_contract_inferred"}:
            continue
        revision = evidence_fingerprint(definition)
        if any(
            e["definition"] is definition or e["fingerprint"] == revision
            for e in evidence.get(identities[key], [])
        ):
            continue
        spec_rows.append(
            {
                "namespace": NAMESPACE,
                "instrument_id": identities[key],
                "fingerprint": revision,
                "definition": definition,
                "evidence_kind": method,
                "policy_version": definition["policy_version"],
                "source_instrument_id": definition.get("source_catalogue_instrument_id"),
                "source_observation_id": definition.get("source_api_observation_id"),
                "source_observed_at": definition.get("source_observed_at"),
            }
        )
    await bulk(
        c,
        """INSERT INTO historical_specification_evidence(namespace,instrument_id,fingerprint,definition,evidence_kind,policy_version,source_instrument_id,source_observation_id,source_observed_at)
     SELECT value->>'namespace',value->>'instrument_id',value->>'fingerprint',value->>'definition',value->>'evidence_kind',value->>'policy_version',value->>'source_instrument_id',value->>'source_observation_id',value->>'source_observed_at' FROM json_each(?) WHERE true
     ON CONFLICT(namespace,instrument_id,fingerprint) DO NOTHING""",
        spec_rows,
    )
    membership: list[dict[str, Any]] = []
    for key, members in families.items():
        for member in members:
            start_text, end_text = bounds(member)
            definition = {
                "identity_key": identity_key(member),
                "method": "catalogue_inferred",
                "policy_version": POLICY_VERSION,
                "observed_at": member.get("observed_at"),
                "source_api_observation_id": member.get("api_id"),
                "source_snapshot_sha256": fingerprint(member.get("raw")),
                "historically_verified": False,
                "historical_family_complete": False,
                "instrument_facts": option_identity(member),
                "assumed_applicable_from": start_text,
                "assumed_applicable_to": end_text,
            }
            membership.append(
                {
                    "family_id": family_ids[key],
                    "namespace": NAMESPACE,
                    "instrument_id": identities[identity_key(member)],
                    "method": "catalogue_inferred",
                    "fingerprint": fingerprint(
                        {
                            k: v
                            for k, v in definition.items()
                            if k not in {"observed_at", "source_api_observation_id"}
                        }
                    ),
                    "definition": definition,
                }
            )
    raw_by_id = {row["id"]: row for row in raw}
    for local_id, result in discoveries.items():
        row = raw_by_id[local_id]
        key = (
            row["exchange"],
            row["instrument_type"],
            row["market_category"],
            row["scope_identifier"],
        )
        for symbol in result["symbols"]:
            target_key = "/".join((*key[:3], symbol))
            if target_key not in identities:
                continue
            definition = {
                "identity_key": target_key,
                "local_archive_id": local_id,
                "input_sha256": row["sha256"],
                "policy_version": POLICY_VERSION,
                "method": "archive_derived",
                "historically_verified": False,
                "historical_family_complete": False,
                "assumed_applicable_from": row["start_at"],
                "assumed_applicable_to": row["end_at"],
                "instrument_facts": option_identity(by_key[target_key]),
            }
            membership.append(
                {
                    "family_id": family_ids[key],
                    "namespace": NAMESPACE,
                    "instrument_id": identities[target_key],
                    "method": "archive_derived",
                    "fingerprint": fingerprint(definition),
                    "definition": definition,
                }
            )
    if membership:
        prior_membership = {
            (r["family_id"], r["instrument_id"], r["fingerprint"])
            for r in await records(
                c,
                """SELECT m.family_id,m.instrument_id,m.fingerprint
                FROM json_each(?) k CROSS JOIN historical_family_membership_evidence m
                WHERE m.family_id=k.value->>0 AND m.instrument_id=k.value->>1 AND m.fingerprint=k.value->>2""",
                ([(r["family_id"], r["instrument_id"], r["fingerprint"]) for r in membership],),
            )
        }
        missing_membership = [
            m
            for m in membership
            if (m["family_id"], m["instrument_id"], m["fingerprint"]) not in prior_membership
        ]
    else:
        missing_membership = []
    await bulk(
        c,
        """INSERT INTO historical_family_membership_evidence(family_id,namespace,instrument_id,method,fingerprint,definition)
     SELECT value->>'family_id',value->>'namespace',value->>'instrument_id',value->>'method',value->>'fingerprint',value->>'definition' FROM json_each(?) WHERE true ON CONFLICT DO NOTHING""",
        missing_membership,
    )
    # Evaluate actual persisted evidence for each retained raw interval.
    persisted = evidence
    if spec_rows:
        persisted.update(await load_evidence(c, [s["instrument_id"] for s in spec_rows]))
    pairs: dict[str, list[str]] = defaultdict(list)
    for k, item in by_key.items():
        if item["exchange"] == "bitget" and item["instrument_type"] == "spot":
            pairs[f"{item['base_asset']}/{item['quote_asset']}".upper()].append(k)
    blocked_ids = {b["local_id"] for b in blockers}
    eligible = 0
    for row in raw:
        if row["scope_kind"] == "family":
            discovery = discoveries.get(row["id"])
            keys = (
                [
                    "/".join((row["exchange"], row["instrument_type"], row["market_category"], s))
                    for s in discovery["symbols"]
                ]
                if discovery
                else []
            )
        else:
            key = "/".join(
                (
                    row["exchange"],
                    row["instrument_type"],
                    row["market_category"],
                    row["scope_identifier"],
                )
            )
            if (
                key not in by_key
                and row["exchange"] == "bitget"
                and row["instrument_type"] == "spot"
            ):
                matches = pairs[row["scope_identifier"].upper()]
                key = matches[0] if len(matches) == 1 else key
            keys = [key]
            if key not in by_key:
                resolutions.setdefault(
                    key,
                    {"inference_method": "unresolved", "missing_fields": ["catalogue_identity"]},
                )
        ready = bool(keys) and row.get("start_at") is not None and row.get("end_at") is not None
        for key in keys:
            if key not in by_key:
                ready = False
            try:
                chosen = select_evidence(
                    [
                        e
                        for e in persisted.get(identities.get(key, -1), [])
                        if covers(e, row["start_at"], row["end_at"])
                    ]
                )
                if not chosen or valid_spec(chosen["definition"]):
                    ready = False
            except ValueError:
                ready = False
        if ready:
            eligible += 1
        elif row["id"] not in blocked_ids:
            blockers.append(
                {
                    "local_id": row["id"],
                    "reason": "No operationally acceptable historical specification/member evidence.",
                    "identity_keys": keys,
                }
            )
    counts: Counter[str] = Counter(
        {
            key: 0
            for key in (
                "historically_verified",
                "historical_declaration",
                "catalogue_inferred",
                "reference_contract_inferred",
                "unresolved",
            )
        }
    )
    counts.update(
        d.get(
            "inference_method",
            "historically_verified" if d.get("historically_verified") else "historical_declaration",
        )
        for d in resolutions.values()
    )
    report: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "environment": database_purpose(),
        "policy_version": POLICY_VERSION,
        "status": "complete" if eligible == len(raw) else "partial",
        "concrete_instruments": dict(counts),
        "catalogue_examined": len(catalogue) + len(dependency_rows),
        "new_specifications": len(spec_rows),
        "instrument_families": {
            "discovered": len(family_ids),
            "members_resolved": len({(m["family_id"], m["instrument_id"]) for m in membership}),
            "archive_derived_members": len(
                {
                    (m["family_id"], m["instrument_id"])
                    for m in membership
                    if m["method"] == "archive_derived"
                }
            ),
            "incomplete_families": len(family_ids),
        },
        "archive_discovery": {"decoded": decoded, "cache_reused": reused},
        "normalization_readiness": {
            "eligible_archives": eligible,
            "blocked_archives": len(raw) - eligible,
            "registered_archives": len(raw),
        },
        "blockers": blockers,
        "assumptions": "Inferred applicability follows the explicitly approved project policy; no historical completeness or independent verification is claimed.",
    }
    async with c.transaction():
        await c.execute(
            "INSERT INTO historical_metadata_enrichment_runs(id,environment,policy_version,report) VALUES(?,?,?,?)",
            (run_id, report["environment"], POLICY_VERSION, json_text(serial(report))),
        )
    write_job(operation / "enrichment-report.json", report)
    return report


async def enrich_registry(
    dsn: str,
    paths: ProjectPaths,
    *,
    scope: EnrichmentScope | None = None,
    archive_ids: tuple[int, ...] | None = None,
    profile_root: Path | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Append eligible revisions. An empty ID selection can never request a full rebuild."""
    if archive_ids is not None:
        if scope is not None:
            raise FinThesisError("Choose either local archive IDs or a metadata scope.")
        scope = EnrichmentScope(archive_ids=archive_ids)
    async with database_connection(dsn) as c:
        try:
            async with c.file_lock("enrichment", wait=False):
                return await enrich(
                    c, paths, scope=scope, profile_root=profile_root, executable=executable
                )
        except BlockingIOError:
            raise FinThesisError(
                "Another historical metadata enrichment operation is active."
            ) from None
