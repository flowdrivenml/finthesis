"""Bounded physical inspection by registry identity, including individual row groups."""

import argparse
import json
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.datasets.query import (
    DatasetRequest,
    browse,
    inspect_physical,
    open_registered,
    timestamp,
)
from forge.historical.archives.storage.files import disk
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.presentation.redaction import redact_fields, sensitive_field
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio.admin_reviews import AdminResult, Input


class PhysicalRequest(Input):
    scope: Literal["file", "publication", "output"]
    reference: str = Field(pattern=r"^(?:[1-9][0-9]{0,18}|[a-f0-9]{64})$")
    view: Literal["partitions", "row_groups", "schema", "head", "lineage", "streams"]
    partition: str | None = Field(default=None, max_length=150)
    offset: int = Field(default=0, ge=0, le=10_000_000)
    limit: int = Field(default=50, ge=1, le=100)
    row_group: int | None = Field(default=None, ge=0, le=10_000_000)
    partition_file: int = Field(default=1, ge=1, le=10_000_000)
    stream_id: str | None = Field(default=None, max_length=180)
    instrument_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")
    data_type: Literal["trades", "depth"] | None = None
    start: str | None = Field(default=None, max_length=64)
    end: str | None = Field(default=None, max_length=64)
    columns: str | None = Field(default=None, max_length=1024)
    wide: bool = False
    publication: bool = False
    checksums: bool = False

    def request(self) -> DatasetRequest:
        if self.scope == "output":
            if len(self.reference) != 64:
                raise HTTPException(422, "Use a complete conversion reference.")
            identity = None
        else:
            if (
                len(self.reference) > 19
                or not self.reference.isdigit()
                or not 0 < int(self.reference) < 2**63
            ):
                raise HTTPException(422, "Choose a positive registry ID.")
            identity = int(self.reference)
        if self.view == "lineage" and self.scope != "file":
            raise HTTPException(
                422, "Select a primary file to inspect contributions or publication lineage."
            )
        try:
            start = timestamp(self.start) if self.start else None
            end = timestamp(self.end) if self.end else None
        except argparse.ArgumentTypeError as error:
            raise HTTPException(422, str(error)) from error
        if start is not None and end is not None and end <= start:
            raise HTTPException(422, "Start must precede the exclusive end.")
        args = DatasetRequest(
            "partitions" if self.view == "row_groups" else self.view,
            id=identity if self.scope == "file" else None,
            publication_id=identity if self.scope == "publication" else None,
            output_ref=self.reference if self.scope == "output" else None,
            publication=self.publication,
            checksums=self.checksums,
            limit=self.limit,
            offset=self.offset,
            partition=self.partition,
            partition_file=self.partition_file,
            row_group=self.row_group,
            row_groups=self.view == "row_groups",
            stream_id=self.stream_id,
            instrument_id=int(self.instrument_id) if self.instrument_id else None,
            data_type=self.data_type,
            start=start,
            end=end,
            wide=self.wide,
            precise=True,
            column=[item.strip() for item in self.columns.split(",") if item.strip()]
            if self.columns
            else None,
        )
        return args


def project(row: dict[str, Any], *, checksums: bool) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in row.items():
        if (
            key
            in {
                "path",
                "paths",
                "publication",
                "storage_root",
                "manifest_path",
                "storage_path",
                "evidence",
                "operation_details",
            }
            or sensitive_field(key)
            or ("sha256" in key and not checksums)
        ):
            continue
        text = (
            json.dumps(redact_fields(cast(object, value)), default=str, ensure_ascii=False)
            if isinstance(value, (dict, list))
            else str(value)
        )
        result[key] = safe_text(text[:4096]) + ("…" if len(text) > 4096 else "")
    return result


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()
    paths = context.paths

    @api.post("/physical")
    async def physical(request: PhysicalRequest) -> AdminResult:
        args = request.request()
        rows: list[dict[str, str]] = []
        if request.view == "lineage":
            result = await browse(paths, args)
            for section in (
                "counts",
                "selected",
                "raw",
                "parents",
                "publication_raw",
                "publication_datasets",
            ):
                if section not in result:
                    continue
                items = result[section]
                for item in (
                    cast(list[dict[str, Any]], items) if isinstance(items, list) else [items]
                ):
                    rows.append({"Scope": section, **project(item, checksums=request.checksums)})
        else:
            async with (
                database_connection(database_dsn(paths.root)) as connection,
                connection.transaction(readonly=True),
            ):
                dataset = await open_registered(connection, args)
            if request.view == "streams":
                items = [
                    {
                        **stream.membership(),
                        "kind": stream.kind,
                        "rows": stream.exact_rows,
                        "files": len(stream.files),
                    }
                    for stream in dataset.streams_by_key[
                        request.offset : request.offset + request.limit
                    ]
                ]
            else:
                result = await disk(inspect_physical, dataset, args)
                key = {
                    "partitions": "partitions",
                    "row_groups": "row_groups",
                    "head": "rows",
                    "schema": "columns",
                }[request.view]
                items = result[key]
                if request.view == "schema":
                    items = items[request.offset : request.offset + request.limit]
            rows = [project(item, checksums=False) for item in items]
        if len(json.dumps(rows)) > 1_048_576:
            raise HTTPException(422, "Reduce the row limit or choose fewer columns.")
        return AdminResult(
            message=f"{request.scope.capitalize()} {request.reference} · {len(rows)} records shown. Long cells are abbreviated.",
            rows=rows,
        )

    return api
