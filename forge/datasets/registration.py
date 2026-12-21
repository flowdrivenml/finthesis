"""Persist Engine-supplied publication metadata in a single registry transaction."""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from forge.datasets.legacy_summaries import legacy_file_summaries
from forge.shared.database.sqlite import AsyncConnection, TupleRow, json_text
from forge.shared.errors import FinThesisError


@dataclass
class Timings:
    durations: dict[str, float]
    phase: str = "metadata_preparation"

    @contextmanager
    def measure(self, name: str) -> Generator[None]:
        self.phase = name
        start = perf_counter_ns()
        try:
            yield
        finally:
            self.durations[name] = self.durations.get(name, 0.0) + (perf_counter_ns() - start) / 1e6


@dataclass(frozen=True)
class File:
    path: str
    relative: str
    digest: str
    start: int
    end: int
    details: str
    archives: tuple[tuple[int, str], ...]
    parents: tuple[int, ...]


@dataclass(frozen=True)
class Publication:
    namespace: str
    engine: str
    operation: str
    root: str
    manifest: str
    kind: str
    evidence: str
    files: tuple[File, ...]
    parents: str
    raw: str


def file_summaries(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Read retained summaries, including pre-v1 registrations for inspection."""
    if "registration_version" not in evidence:
        return legacy_file_summaries(evidence)
    if evidence["registration_version"] != 1 or evidence.get("verified") is not True:
        raise FinThesisError("Unsupported or unverified Engine registration evidence.")
    return evidence["file_summaries"]


def prepare_publication(
    evidence: dict[str, Any],
    *,
    execution: dict[str, Any] | None = None,
    raw: set[tuple[int, str]] | None = None,
    parents: list[int] | None = None,
) -> Publication:
    """Resolve registry references and encode metadata before requesting the writer."""
    if (
        any(
            type(evidence.get(key)) is not int or evidence[key] != 1
            for key in ("registration_version", "schema_version")
        )
        or evidence.get("verified") is not True
    ):
        raise FinThesisError("Missing or unsupported Engine registration evidence.")
    root = Path(evidence["path"])
    if (
        not root.is_absolute()
        or ".." in root.parts
        or str(root / "manifest.json") != evidence["manifest_path"]
    ):
        raise FinThesisError("Invalid Engine publication destination.")
    selected = evidence.get("selected_primary")
    allowed = set(parents or ())
    links = evidence.get("raw_links_by_path", {})
    files: list[File] = []
    names: set[str] = set()
    for summary in file_summaries(evidence):
        relative = summary["path"]
        if selected is not None and selected != relative:
            continue
        name = Path(relative)
        if (
            not name.parts
            or name.is_absolute()
            or ".." in name.parts
            or str(name) != relative
            or relative in names
        ):
            raise FinThesisError("Unsafe or duplicate Engine primary file reference.")
        names.add(relative)
        contributors = tuple(summary["contributing_dataset_ids"])
        if not allowed.issuperset(contributors):
            raise FinThesisError("File contribution is missing from the publication selection.")
        sources = summary["source_paths"]
        if any(source not in links for source in sources):
            raise FinThesisError("File contribution is missing from the raw archive selection.")
        files.append(
            File(
                str(root / name),
                relative,
                evidence["inventory_sha256"][relative],
                summary["start_timestamp_ns"],
                summary["end_timestamp_ns"],
                json_text(summary),
                tuple(sorted({links[source] for source in sources})),
                contributors,
            )
        )
    if not files:
        raise FinThesisError("Requested file is not a primary manifest member.")
    shared = {
        **{
            k: v
            for k, v in evidence.items()
            if k not in {"selected_primary", "expected_raw_sha256", "expected_archive_ids"}
        },
        "execution": execution,
        "selected_raw_inputs": sorted(raw or ()),
        "selected_dataset_inputs": parents or [],
    }
    return Publication(
        evidence["instrument_namespace"],
        evidence["engine_dataset_id"],
        evidence["operation"],
        str(root),
        evidence["manifest_path"],
        {"trades": "trade", "depth": "l2", "combined": "trade_l2"}[evidence["content_type"]],
        json_text(shared),
        tuple(files),
        json_text(sorted(allowed)),
        json_text(sorted(raw or ())),
    )


async def _publication(
    c: AsyncConnection[TupleRow], item: Publication, legacy_id: int | None
) -> int:
    if item.parents != "[]":
        cursor = await c.execute(
            """SELECT 1 FROM json_each(?) j LEFT JOIN historical_datasets d
            ON d.id=j.value AND d.status='complete' WHERE d.id IS NULL LIMIT 1""",
            (item.parents,),
        )
        if await cursor.fetchone():
            raise FinThesisError("A selected upstream file is no longer available.")
    if item.raw != "[]":
        cursor = await c.execute(
            """SELECT 1 FROM json_each(?) j LEFT JOIN historical_local_archives l
            ON l.id=j.value->>0 AND l.status='complete' AND l.sha256=j.value->>1
            WHERE l.id IS NULL LIMIT 1""",
            (item.raw,),
        )
        if await cursor.fetchone():
            raise FinThesisError("A selected raw archive is no longer available.")
    cur = await c.execute(
        """INSERT INTO historical_dataset_publications
        (instrument_namespace,engine_dataset_id,operation,storage_root,manifest_path,evidence)
        VALUES(?,?,?,?,?,?)
        ON CONFLICT(instrument_namespace,engine_dataset_id) DO NOTHING RETURNING id""",
        (item.namespace, item.engine, item.operation, item.root, item.manifest, item.evidence),
    )
    row = await cur.fetchone()
    if row:
        publication = row[0]
    else:
        cur = await c.execute(
            """SELECT id,evidence FROM historical_dataset_publications
            WHERE instrument_namespace=? AND engine_dataset_id=?""",
            (item.namespace, item.engine),
        )
        previous = await cur.fetchone()
        assert previous is not None
        publication = previous[0]
        for key, value in json.loads(item.evidence).items():
            if key != "execution" and key in previous[1] and value != previous[1][key]:
                raise FinThesisError(f"Publication {item.engine} conflicts on {key}.")
    retired = await c.execute(
        """SELECT 1 FROM historical_datasets
           WHERE publication_id=? AND status='superseded' LIMIT 1""",
        (publication,),
    )
    if await retired.fetchone():
        raise FinThesisError("This registry publication has been superseded.")
    if legacy_id is None:
        cur = await c.execute(
            """SELECT d.id FROM historical_datasets d
            LEFT JOIN historical_dataset_registration_migrations m ON m.legacy_dataset_id=d.id
            WHERE d.publication_id IS NULL AND m.legacy_dataset_id IS NULL AND
            json_type(d.operation_details,'$.engine_dataset_id') IS NOT NULL AND
            d.operation_details->>'instrument_namespace'=? AND
            d.operation_details->>'engine_dataset_id'=?""",
            (item.namespace, item.engine),
        )
        if await cur.fetchone():
            raise FinThesisError(
                "Migrate the existing aggregate registration before registering its files."
            )
    return publication


async def register_files(
    c: AsyncConnection[TupleRow],
    item: Publication,
    *,
    legacy_id: int | None = None,
    timings: Timings | None = None,
) -> dict[str, Any]:
    if not c.in_transaction:
        raise FinThesisError("Publication registration requires a write transaction.")
    clock = timings or Timings({})
    with clock.measure("publication_persistence"):
        publication = await _publication(c, item, legacy_id)
    results: dict[str, int] = {}
    states: dict[str, str] = {}
    # Bound SQL variables and RETURNING storage. SQLite does not guarantee row order.
    for batch in batched(item.files, 64):
        with clock.measure("file_metadata_persistence"):
            values = ",".join(
                ["(?,?,?,'parquet',?,'complete',utc_now(),?,?,?,?,?,?,?)"] * len(batch)
            )
            params = [
                value
                for f in batch
                for value in (
                    item.kind,
                    f.start,
                    f.end,
                    f.path,
                    item.operation,
                    item.root,
                    item.manifest,
                    f.details,
                    publication,
                    f.relative,
                    f.digest,
                )
            ]
            inserted = await c.execute(
                """INSERT INTO historical_datasets(data_type,start_timestamp_ns,end_timestamp_ns,
                storage_format,storage_path,status,completed_at,operation,storage_root_key,manifest_path,
                operation_details,publication_id,primary_file,file_sha256) VALUES """
                + values
                + """ ON CONFLICT(publication_id,primary_file) WHERE primary_file IS NOT NULL
                DO NOTHING RETURNING primary_file,id""",
                params,
            )
            new = dict(await inserted.fetchall())
            existing: dict[str, tuple[int, str, str]] = {}
            if len(new) != len(batch):
                keys = [f.relative for f in batch if f.relative not in new]
                cur = await c.execute(
                    """SELECT primary_file,id,file_sha256,storage_path FROM historical_datasets
                    WHERE publication_id=? AND status='complete' AND primary_file IN ("""
                    + ",".join(["?"] * len(keys))
                    + ")",
                    (publication, *keys),
                )
                existing = {k: (i, d, p) for k, i, d, p in await cur.fetchall()}
            for f in batch:
                if f.relative in new:
                    results[f.path] = new[f.relative]
                    states[f.path] = "new"
                else:
                    saved = existing.get(f.relative)
                    if saved is None or saved[1:] != (f.digest, f.path):
                        raise FinThesisError(
                            f"File identity conflicts with registered evidence: {f.relative}"
                        )
                    results[f.path] = saved[0]
                    states[f.path] = "reused"
        with clock.measure("relationship_persistence"):
            async with c.cursor() as cur:
                if item.raw != "[]":
                    await cur.executemany(
                        """INSERT INTO historical_dataset_raw_inputs
                        (dataset_id,local_archive_id,input_sha256) VALUES(?,?,?)""",
                        (
                            (new[f.relative], archive, digest)
                            for f in batch
                            if f.relative in new
                            for archive, digest in f.archives
                        ),
                    )
                if item.parents != "[]":
                    await cur.executemany(
                        """INSERT INTO historical_dataset_inputs
                        (dataset_id,input_dataset_id) VALUES(?,?)""",
                        (
                            (new[f.relative], parent)
                            for f in batch
                            if f.relative in new
                            for parent in f.parents
                        ),
                    )
    if legacy_id is not None:
        await c.execute(
            """INSERT INTO historical_dataset_registration_migrations VALUES(?,?)
            ON CONFLICT(legacy_dataset_id) DO NOTHING""",
            (legacy_id, publication),
        )
    return {"publication_id": publication, "files": results, "file_states": states}
