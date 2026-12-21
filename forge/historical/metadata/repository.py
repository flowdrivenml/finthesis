"""Batched authority and append-only evidence access for selected historical inputs."""

import json
from collections import defaultdict
from datetime import datetime
from typing import Any

from forge.historical.metadata.policy import NAMESPACE, POLICY_VERSION, identity_key
from forge.historical.metadata.scope import Connection, Record, records
from forge.shared.database.sqlite import json_text
from forge.shared.errors import FinThesisError


def serial(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str, allow_nan=False))


async def bulk(c: Connection, statement: str, rows: list[Record]) -> None:
    for offset in range(0, len(rows), 500):
        async with c.transaction():
            await c.execute(statement, (json_text(serial(rows[offset : offset + 500])),))


async def ensure_authority(c: Connection, rows: list[Record]) -> dict[str, int]:
    expected = {
        identity_key(r): {
            k: r[k] for k in ("exchange", "instrument_type", "market_category", "symbol")
        }
        for r in rows
    }
    if not expected:
        return {}
    # Catalogue inserts already establish identity via instrument_canonical_mapping.
    # Archive-discovered members may still require an authority record.
    lookup = """SELECT instrument_id,identity_key,definition FROM historical_instrument_authority
        WHERE namespace=? AND identity_key IN (SELECT value FROM json_each(?))"""
    found = await records(c, lookup, (NAMESPACE, list(expected)))
    missing = expected.keys() - {r["identity_key"] for r in found}
    if missing:
        await bulk(
            c,
            """INSERT INTO historical_instrument_authority(namespace,identity_key,definition)
            SELECT value->>'namespace',value->>'identity_key',value->>'definition' FROM json_each(?) WHERE true
            ON CONFLICT(namespace,identity_key) DO NOTHING""",
            [
                {"namespace": NAMESPACE, "identity_key": key, "definition": expected[key]}
                for key in sorted(missing)
            ],
        )
        found.extend(await records(c, lookup, (NAMESPACE, list(missing))))
    for row in found:
        if any(row["definition"].get(k) != v for k, v in expected[row["identity_key"]].items()):
            raise FinThesisError(
                f"Canonical authority definition conflicts with identity {row['identity_key']}."
            )
    return {r["identity_key"]: r["instrument_id"] for r in found}


async def ensure_families(c: Connection, keys: list[tuple[str, ...]]) -> dict[tuple[str, ...], int]:
    if not keys:
        return {}
    lookup = """SELECT f.* FROM json_each(?) k CROSS JOIN historical_family_authority f
        WHERE f.namespace=? AND f.exchange=k.value->>0 AND f.instrument_type=k.value->>1
            AND f.market_category=k.value->>2 AND f.identifier=k.value->>3"""

    async def find(keys: list[tuple[str, ...]]) -> dict[tuple[str, ...], int]:
        return {
            (r["exchange"], r["instrument_type"], r["market_category"], r["identifier"]): r["id"]
            for r in await records(c, lookup, (keys, NAMESPACE))
        }

    result = await find(keys)
    missing = sorted(set(keys) - result.keys())
    if missing:
        await bulk(
            c,
            """INSERT INTO historical_family_authority(namespace,exchange,instrument_type,market_category,identifier)
            SELECT value->>'namespace',value->>'exchange',value->>'instrument_type',value->>'market_category',value->>'identifier'
            FROM json_each(?) WHERE true ON CONFLICT DO NOTHING""",
            [
                {
                    "namespace": NAMESPACE,
                    "exchange": k[0],
                    "instrument_type": k[1],
                    "market_category": k[2],
                    "identifier": k[3],
                }
                for k in missing
            ],
        )
        result.update(await find(missing))
    return result


async def load_evidence(c: Connection, ids: list[int]) -> dict[int, list[Record]]:
    result: dict[int, list[Record]] = defaultdict(list)
    if ids:
        for row in await records(
            c,
            """SELECT instrument_id,id,evidence_kind,fingerprint,policy_version,definition
            FROM historical_specification_evidence WHERE namespace=?
            AND instrument_id IN (SELECT value FROM json_each(?))""",
            (NAMESPACE, ids),
        ):
            if (
                row["evidence_kind"] != "catalogue_inferred"
                or row["policy_version"] == POLICY_VERSION
            ):
                result[row["instrument_id"]].append(row)
    return result


def covers(row: Record, start: datetime | None, end: datetime | None) -> bool:
    d = row["definition"]
    inferred = row.get("evidence_kind") in {"catalogue_inferred", "reference_contract_inferred"}
    a = d.get("assumed_applicable_from") if inferred else d.get("valid_from")
    b = d.get("assumed_applicable_to") if inferred else d.get("valid_to")
    if (
        (not inferred and (a is None or b is None))
        or (start is not None and a is None)
        or (end is not None and b is None)
    ):
        return False
    return (
        a is None or start is None or datetime.fromisoformat(a.replace("Z", "+00:00")) <= start
    ) and (b is None or end is None or datetime.fromisoformat(b.replace("Z", "+00:00")) >= end)
