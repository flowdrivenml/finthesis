"""Registry-scoped explorer. Bounded reads include older retained publications."""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.datasets import MarketData, workspace_inventory
from forge.datasets.dataset import Dataset
from forge.datasets.metadata import bounds, content, interval_matches, timestamp_ns
from forge.datasets.physical import COLUMN_MEANINGS
from forge.historical.archives.storage.files import disk
from forge.lab import handoff
from forge.lab.research import open_source, select_rows
from forge.shared.database.connection import selected_registry_id
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import data_checks

# Preserve the warning when inspecting samples created by previous releases.
LEGACY_SAMPLE = "finthesis:synthetic:inspection:v1"

type Stage = Literal["Raw", "Normalized", "Merged", "Converted"]
type Clock = Literal["event_timestamp_ns", "system_timestamp_ns"]
type RawRow = dict[str, Any]
type Bound = Annotated[str, Field(pattern=r"^-?[0-9]{1,19}$")]


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Stage = "Merged"
    offset: int = Field(default=0, ge=0, le=10_000_000)
    search: str = Field(default="", max_length=128)
    exchange: str | None = None
    symbol: str | None = None
    instrument_type: str | None = None
    market_category: str | None = None
    kind: Literal["trade", "trades", "depth"] | None = None
    start: Bound | None = None
    end: Bound | None = None
    sort: str | None = None
    order: Literal["asc", "desc"] | None = None


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=180)
    stream: str = Field(pattern="^[0-9a-f]{64}$")
    start: Bound | None = None
    end: Bound | None = None
    sort: str | None = None
    order: Literal["asc", "desc"] | None = None
    time_field: Clock = "event_timestamp_ns"


class InstrumentSummary(BaseModel):
    instrument_id: str | None = None
    symbol: str | None = None
    exchange: str | None = None
    market_category: str | None = None
    instrument_type: str | None = None
    data_types: list[str] = Field(default_factory=list)


class Row(BaseModel):
    key: str
    stage: Stage
    publication: str | None
    engine_publication: str | None
    output_ref: str | None
    target_quote: str | None
    exchange: str | None
    symbol: str | None
    instrument_type: str | None
    market_category: str | None
    data_type: str | None
    start: str | None
    finish: str | None
    file_count: str | None
    recorded_bytes: str | None
    state: str
    synthetic: bool = False
    instrument_count: int | None = None
    instruments: list[InstrumentSummary] = Field(default_factory=list[InstrumentSummary])


class Page(BaseModel):
    rows: list[Row]
    more: bool


class Summary(BaseModel):
    registered: str
    with_history: str
    exchanges: str
    storage: dict[str, tuple[str | None, str]]


class Stream(BaseModel):
    key: str
    stream_id: str
    kind: str
    exchange: str
    symbol: str | None
    instrument_type: str | None
    market_category: str | None
    instrument_id: str | None
    start: str | None
    finish: str | None
    event_count: str | None = None
    files: list[str]
    fingerprint: str | None


class Entry(BaseModel):
    label: str
    value: str


class Detail(BaseModel):
    row: Row
    streams: list[Stream] = Field(default_factory=list[Stream])
    instruments: list[InstrumentSummary] = Field(default_factory=list[InstrumentSummary])
    lineage: list[Entry] = Field(default_factory=list[Entry])
    partitions: list[Entry] = Field(default_factory=list[Entry])
    requested_start_ns: str | None = None
    requested_end_ns: str | None = None
    reason: str | None = None


class Column(BaseModel):
    name: str
    type: str
    meaning: str | None


class Preview(BaseModel):
    fields: list[Column] = Field(serialization_alias="schema")
    rows: list[dict[str, str | None]]
    limited: bool
    input_limit: int = 4096
    unit: str = "physical rows"


def _text(value: object) -> str | None:
    if isinstance(value, datetime):
        return str(timestamp_ns(value))
    return None if value is None else str(value)


def _key(stage: Stage, row: RawRow, registry: str) -> str:
    if stage == "Raw":
        anchor = row["archives"][0]
    elif stage == "Normalized":
        anchor = row["primary_files"][0]
    elif stage == "Merged":
        anchor = row["publication"]
    else:
        anchor = row["output_ref"]
    identity = [
        registry,
        stage,
        anchor,
        *(
            row.get(k)
            for k in (
                "engine_publication",
                "primary_files",
                "stream",
                "instrument",
                "data_type",
                "target_quote",
                "archives",
            )
        ),
    ]
    return f"{stage}.{anchor}." + hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _group_instruments(raw_members: list[dict[str, Any]]) -> list[InstrumentSummary]:
    """Group data types strictly when canonical financial instrument identity matches."""
    grouped: dict[tuple[str | None, ...], tuple[dict[str, str | None], set[str]]] = {}
    for item in raw_members:
        exchange = _text(item.get("exchange"))
        instrument_id = _text(item.get("instrument_id"))
        symbol = _text(item.get("symbol"))
        market_category = _text(item.get("market_category"))
        instrument_type = _text(item.get("instrument_type"))
        kind = _text(item.get("kind"))
        key = (exchange, instrument_id, symbol, market_category, instrument_type)
        if key not in grouped:
            grouped[key] = (
                {
                    "exchange": exchange,
                    "instrument_id": instrument_id,
                    "symbol": symbol,
                    "market_category": market_category,
                    "instrument_type": instrument_type,
                },
                set(),
            )
        if kind:
            grouped[key][1].add(kind)
    return [
        InstrumentSummary(**meta, data_types=sorted(kinds))
        for _, (meta, kinds) in sorted(
            grouped.items(),
            key=lambda kv: tuple(part or "" for part in kv[0]),
        )
    ]


def _row(stage: Stage, row: RawRow, registry: str) -> Row:
    raw_value = row.get("members")
    raw_members = (
        [
            cast(dict[str, Any], item)
            for item in cast(list[object], raw_value)
            if isinstance(item, dict)
        ]
        if isinstance(raw_value, list)
        else []
    )
    instruments = _group_instruments(raw_members)
    count_val = row.get("instruments")
    instrument_count = (
        int(count_val)
        if isinstance(count_val, int) and not isinstance(count_val, bool)
        else len(instruments)
        if instruments
        else None
    )
    return Row(
        key=_key(stage, row, registry),
        stage=stage,
        publication=_text(row.get("publication")),
        engine_publication=_text(row.get("engine_publication")),
        output_ref=_text(row.get("output_ref")),
        target_quote=_text(row.get("target_quote")),
        exchange=row.get("exchange") or ", ".join(row.get("exchanges") or []) or None,
        symbol=row.get("symbol"),
        instrument_type=row.get("instrument_type"),
        market_category=row.get("market_category") or ", ".join(row.get("markets") or []) or None,
        data_type=row.get("data_type") or ", ".join(row.get("kinds") or []) or None,
        start=_text(row["start"]),
        finish=_text(row["finish"]),
        file_count=_text(row["file_count"]),
        recorded_bytes=_text(row["recorded_bytes"]),
        state=row["state"],
        synthetic=bool(row.get("synthetic")),
        instrument_count=instrument_count,
        instruments=instruments,
    )


async def lookup(ctx: ApplicationContext, key: str) -> tuple[Row, RawRow, str]:
    registry = await selected_registry_id(ctx.paths.root)
    stage, _, rest = key.partition(".")
    anchor, _, _ = rest.partition(".")
    if stage in ("Raw", "Normalized", "Merged", "Converted") and len(anchor) <= 64:
        offset = 0
        while True:
            rows, more = await workspace_inventory.stage_page(
                ctx.paths, stage, offset, anchor=anchor
            )
            for raw in rows:
                if _key(stage, raw, registry) == key:
                    return _row(stage, raw, registry), raw, registry
            if not more:
                break
            offset += len(rows)
    raise HTTPException(409, "The inventory or registry changed. Select the data again.")


DISPLAY_ONLY = frozenset({"synthetic", "members"})


async def _choices(
    ctx: ApplicationContext, row: Row, raw: RawRow, registry: str
) -> tuple[handoff.Group, ...]:
    if row.stage == "Raw" or len(raw.get("primary_files", [])) > 256:
        raise HTTPException(422, "Choose a registered stream with at most 256 primary files.")
    # Inventory rows also carry display aggregates, which are not stream filters.
    clean = {k: v for k, v in raw.items() if k not in DISPLAY_ONLY}
    (groups,) = await handoff.choices(
        ctx.paths, row.stage, [clean], registry=registry, testing=ctx.testing
    )
    return groups


def _stream_key(group: handoff.Group) -> str:
    return hashlib.sha256(group.model_dump_json().encode()).hexdigest()


async def selected(
    ctx: ApplicationContext, request: Selection, *additional: str
) -> tuple[handoff.Group, ...]:
    streams = (request.stream, *additional)
    if len(set(streams)) != len(streams):
        raise HTTPException(422, "Select each stream once.")
    row, raw, registry = await lookup(ctx, request.key)
    try:
        groups = await _choices(ctx, row, raw, registry)
        index = {_stream_key(group): group for group in groups}
        if len(index) != len(groups) or any(stream not in index for stream in streams):
            raise ValueError("Ambiguous or stale stream selection.")
    except (ValueError, OSError, FinThesisError) as e:
        raise HTTPException(
            409, "The selected stream or its files changed. Refresh the selection."
        ) from e
    try:
        lo, hi = bounds(request.start, request.end)
        return tuple(
            index[stream].interval(start=lo, end=hi, time_field=request.time_field)
            for stream in streams
        )
    except ValueError as e:
        raise HTTPException(
            422, "Use valid increasing UTC bounds inside the applied selection."
        ) from e


def _market(ctx: ApplicationContext) -> MarketData:
    return MarketData(root=ctx.paths.root, data_root=ctx.paths.data_root)


def _describe(ds: Dataset, groups: tuple[handoff.Group, ...], row: Row) -> Detail:
    detail = Detail(row=row)
    if ds.requested_interval:
        detail.requested_start_ns, detail.requested_end_ns = map(str, ds.requested_interval)
    for group in groups:
        member = group.members[0]
        req = member.request
        identity = select_rows(ds, req).membership
        detail.streams.append(
            Stream(
                key=_stream_key(group),
                stream_id=req.stream_id,
                kind=req.kind,
                exchange=member.exchange,
                symbol=_text(identity.get("symbol")),
                instrument_type=_text(identity.get("instrument_type")),
                market_category=_text(identity.get("market_category")),
                instrument_id=_text(req.instrument_id),
                fingerprint=req.fingerprint,
                start=row.start
                if row.stage == "Normalized"
                else _text(identity.get("observed_start_ns")),
                finish=row.finish
                if row.stage == "Normalized"
                else _text(identity.get("observed_end_ns")),
                files=[str(m.source.file_id) for m in group.members if m.source.file_id],
            )
        )
    detail.instruments = _group_instruments(
        [
            {
                "instrument_id": s.instrument_id,
                "symbol": s.symbol,
                "exchange": s.exchange,
                "market_category": s.market_category,
                "instrument_type": s.instrument_type,
                "kind": s.kind,
            }
            for s in detail.streams
        ]
    )
    if ds.instrument_namespace == LEGACY_SAMPLE:
        row.synthetic = True
    evidence = ds.lineage()
    for item in ds.specifications[:100]:
        reference = item.get("reference_instrument")
        detail.lineage.append(
            Entry(
                label="Specification · " + str(item["kind"]).replace("_", " "),
                value=(
                    f"{item['identity_key']} · evidence {item['evidence_id']} · normalized publication "
                    f"{item['source_publication_id']} · {item['fingerprint']}"
                    + (f" · reference {reference}" if reference else "")
                ),
            )
        )
    if len(ds.specifications) > 100:
        detail.lineage.append(
            Entry(
                label="More specifications", value="Inspect complete evidence in Dataset.lineage()."
            )
        )
    inputs: list[RawRow] = evidence.get("input_datasets") or []
    for item in inputs[:100]:
        if item.get("dataset_id") is not None:
            detail.lineage.append(
                Entry(label="Input engine dataset", value=str(item["dataset_id"]))
            )
    tasks: list[object] = evidence.get("source_tasks") or []
    for task in tasks[:100]:
        if isinstance(task, int):
            detail.lineage.append(Entry(label="Source task", value=str(task)))
    for label, value in [
        ("Registry publication", row.publication),
        ("Indexed conversion", row.output_ref),
        ("Engine publication", row.engine_publication),
        ("Manifest SHA-256", ds.manifest_sha256),
    ]:
        if value is not None:
            detail.lineage.append(Entry(label=label, value=value))
    for file_id in groups[0].members if row.stage == "Normalized" else ():
        detail.lineage.append(Entry(label="Primary file", value=str(file_id.source.file_id)))
    for part in ds.partitions()[:100]:
        info = part.info()
        detail.partitions.append(
            Entry(
                label=f"File {ds.dataset_id} · {part.reference}"
                if ds.dataset_id
                else part.reference,
                value=f"{info['rows']} physical rows · {info['row_groups']} row groups",
            )
        )
    return detail


async def _detail(ctx: ApplicationContext, key: str) -> Detail:
    row, raw, registry = await lookup(ctx, key)
    if row.stage == "Raw":
        return Detail(
            row=row,
            lineage=[Entry(label="Archive", value=x) for x in raw["archives"][:100]],
            reason="Normalize the archive before selecting it for research.",
        )
    try:
        groups = await _choices(ctx, row, raw, registry)
        ds = await open_source(_market(ctx), groups[0].members[0].source)
        return await disk(_describe, ds, groups, row)
    except (ValueError, OSError, FinThesisError):
        return Detail(
            row=row,
            reason="No reproducible stream. Check the manifest, registry and primary files.",
        )


def _cell(value: Any) -> str | None:
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str, ensure_ascii=False)
    return _text(value)


def _preview(ds: Dataset, member: handoff.Member, remaining: int, budget: int) -> Preview:
    rows = select_rows(ds, member.request)
    schema = ds.schema()
    fields = [
        Column(name=f.name, type=str(f.type), meaning=COLUMN_MEANINGS.get(f.name)) for f in schema
    ]
    projection = [
        c.name
        for c in fields
        if c.name not in ({"depth"} if member.request.kind == "trades" else {"trade"})
    ]
    frame = rows.head(remaining, columns=projection[:32], input_rows=budget)
    result: list[dict[str, str | None]] = []
    for record in frame.to_dicts():
        result.append({k: _cell(v) for k, v in record.items()})
    return Preview(fields=fields, rows=result, limited=ds.info()["rows"] > budget)


async def _read(ctx: ApplicationContext, request: Selection) -> Preview:
    (group,) = await selected(ctx, request)
    result = Preview(fields=[], rows=[], limited=False)
    market = _market(ctx)
    budget = result.input_limit
    for member in group.members:
        if budget <= 0 or len(result.rows) >= 50:
            result.limited = True
            break
        ds = await open_source(market, member.source)
        page = await disk(_preview, ds, member, 50 - len(result.rows), budget)
        if result.fields and page.fields != result.fields:
            raise HTTPException(409, "Selected primary files have different schemas.")
        result.fields = page.fields
        result.rows.extend(page.rows)
        result.limited = page.limited
        budget -= int(ds.info()["rows"])
    return result


async def _matches(ctx: ApplicationContext, row: Row, f: Filters) -> bool:
    lo, hi = bounds(f.start, f.end)
    if row.stage == "Raw" and row.finish and lo is not None and int(row.finish) <= lo:
        return False
    if (lo is not None or hi is not None) and not interval_matches(
        int(row.start) if row.start else None,
        int(row.finish) if row.finish else None,
        lo,
        hi,
        "overlap",
    ):
        return False
    conditions = {
        k: getattr(f, k)
        for k in ("exchange", "symbol", "instrument_type", "market_category")
        if getattr(f, k)
    }
    if not conditions and not f.kind:
        return True
    candidates: list[Stream | Row] = []
    if row.stage in ("Merged", "Converted"):
        candidates.extend((await _detail(ctx, row.key)).streams)
    else:
        candidates.append(row)
    for item in candidates:
        kind = item.kind if isinstance(item, Stream) else item.data_type
        if (
            isinstance(item, Stream)
            and (lo is not None or hi is not None)
            and not interval_matches(
                int(item.start) if item.start else None,
                int(item.finish) if item.finish else None,
                lo,
                hi,
                "overlap",
            )
        ):
            continue
        if all(getattr(item, k) == v for k, v in conditions.items()) and (
            not f.kind or kind and content(kind) == content(f.kind)
        ):
            return True
    return False


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()
    api.include_router(data_checks.router(context))

    @api.get("/datasets")
    async def inventory(filters: Annotated[Filters, Query()]) -> Page:
        registry = await selected_registry_id(context.paths.root)
        try:
            bounds(filters.start, filters.end)
        except ValueError as exc:
            raise HTTPException(
                422, "Invalid UTC interval. Use increasing signed nanosecond bounds."
            ) from exc
        items, more = await workspace_inventory.stage_page(
            context.paths,
            filters.stage,
            filters.offset,
            filters.search,
            label_namespace=LEGACY_SAMPLE,
            sort=filters.sort,
            order=filters.order,
        )
        rows = [_row(filters.stage, item, registry) for item in items]
        return Page(rows=[row for row in rows if await _matches(context, row, filters)], more=more)

    @api.get("/datasets/summary")
    async def summary() -> Summary:
        value = await workspace_inventory.summary(context.paths)
        return Summary(
            registered=str(value.registered),
            with_history=str(value.with_history),
            exchanges=str(value.exchanges),
            storage={k: (_text(v), str(missing)) for k, (v, missing) in value.storage.items()},
        )

    @api.get("/datasets/{key}")
    async def detail(key: str) -> Detail:
        return await _detail(context, key)

    @api.post("/previews/rows")
    async def preview(request: Selection) -> Preview:
        return await _read(context, request)

    return api
