"""Add data, step by step. Every step can safely run again after a failure.

The file is cleaned first, so a bad file fails before anything is saved and the
covered period comes from its own first and last event. Then: exchange,
instrument, rules, file layout, registration and normalization.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from forge.catalog.models import Exchange, Specification
from forge.catalog.models import Instrument as CatalogInstrument
from forge.catalog.service import add, rows
from forge.historical.added import cleaner, layout
from forge.historical.added.models import AddRequest, Market
from forge.historical.engine.managed import checksum
from forge.historical.metadata.resolution import specification
from forge.historical.normalization.service import write_job
from forge.historical.profiles import service as profiles
from forge.historical.registration import service as registration
from forge.shared.config.toml import dumps
from forge.shared.database.connection import database_connection, database_dsn
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

STEPS = ("clean", "exchange", "instrument", "rules", "layout", "register", "normalize")
Progress = Callable[[str], None]


def root(paths: ProjectPaths) -> Path:
    """Originals, cleaned files and the answers behind them."""
    return paths.data_root / "added"


def source_file(paths: ProjectPaths, value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = paths.root / path
    if path.is_symlink() or not path.is_file():
        raise FinThesisError(f"Choose a regular file: {value}")
    return path.resolve()


def signature(inspection: dict[str, Any]) -> str:
    """The same layout: same format, column names and kind of data."""
    value = [
        inspection["format"],
        inspection["answers"]["data"],
        [c["name"] for c in inspection["columns"]],
    ]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:24]


def plain(value: Any) -> Any:
    if isinstance(value, dict):
        items = cast("dict[str, Any]", value).items()
        return {k: plain(v) for k, v in items if v is not None}
    if isinstance(value, list):
        return [plain(v) for v in cast("list[Any]", value)]
    return value


def remembered(paths: ProjectPaths, key: str) -> dict[str, Any] | None:
    path = root(paths) / ".layouts" / f"{key}.toml"
    try:
        return tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return None


def remember(paths: ProjectPaths, request: AddRequest) -> None:
    if request.signature is None:
        return
    path = root(paths) / ".layouts" / f"{request.signature}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    document = request.model_dump(mode="json", exclude={"file", "markets", "signature"})
    document["answers"].pop("symbols", None)
    path.write_text(dumps(plain(document)))


def inspect(
    paths: ProjectPaths,
    file: str,
    *,
    answers: dict[str, Any] | None = None,
    data: str | None = None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Suggestions for one file. Changes nothing."""
    source = source_file(paths, file)
    result = cleaner.inspect(paths, source, answers=answers, data=data, executable=executable)
    result["signature"] = signature(result)
    result["file"] = str(source)
    saved = remembered(paths, result["signature"])
    result["remembered"] = saved
    if saved and answers is None:
        # Fill in what the user chose last time; the preview still shows the result.
        replay = cleaner.inspect(paths, source, answers=saved["answers"], executable=executable)
        for field in ("answers", "measured", "problem", "scope", "columns", "rows"):
            result[field] = replay[field]
    return result


def period(first_ns: int, last_ns: int) -> tuple[datetime, datetime]:
    """Microsecond bounds that contain every event; the end is exclusive."""
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    return (
        epoch + timedelta(microseconds=first_ns // 1000),
        epoch + timedelta(microseconds=last_ns // 1000 + 1),
    )


async def status(
    paths: ProjectPaths,
    exchange: str,
    instrument_type: str,
    market_category: str,
    symbol: str,
    first_ns: int | None = None,
    last_ns: int | None = None,
) -> dict[str, Any]:
    """What the catalogue already knows about one market, for these dates."""
    result: dict[str, Any] = {"exchange": None, "instrument": None, "rules": None}
    async with database_connection(database_dsn(paths.root)) as c:
        found = await rows(c, "SELECT code,name FROM catalog_exchanges WHERE code=?", (exchange,))
        if not found:
            return result
        result["exchange"] = found[0]
        instruments = await rows(
            c,
            """SELECT i.symbol,i.base_asset,i.quote_asset,i.settlement_asset FROM
            catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id
            WHERE (e.code,i.instrument_type,i.market_category,i.symbol)=(?,?,?,?)""",
            (exchange, instrument_type, market_category, symbol),
        )
        if not instruments:
            return result
        result["instrument"] = instruments[0]
        if first_ns is None or last_ns is None:
            return result
        start, end = period(first_ns, last_ns)
        try:
            _, definition, _ = await specification(
                c,
                f"{exchange}/{instrument_type}/{market_category}/{symbol}",
                {"start_at": start, "end_at": end},
                declared_only=True,
            )
        except FinThesisError:
            return result
        result["rules"] = definition
    return result


def import_id(source_sha256: str, request: AddRequest) -> str:
    """A retry of the same file and choices resumes the same import."""
    value = request.model_dump(mode="json", exclude={"file", "signature"})
    return hashlib.sha256(json.dumps([source_sha256, value], sort_keys=True).encode()).hexdigest()[
        :20
    ]


def keep_original(source: Path, directory: Path, digest: str) -> Path:
    """Copy the user's file unchanged; never modify or replace an earlier copy."""
    kept = directory / "original" / source.name
    if kept.is_file() and checksum(kept) == digest:
        return kept
    kept.parent.mkdir(parents=True, exist_ok=True)
    temporary = kept.parent / f".copy-{os.getpid()}"
    try:
        shutil.copyfile(source, temporary)
        if checksum(temporary) != digest:
            raise FinThesisError("The file changed while it was copied.")
        os.replace(temporary, kept)
    finally:
        temporary.unlink(missing_ok=True)
    return kept


def _cleaned(
    paths: ProjectPaths,
    directory: Path,
    original: Path,
    answers: dict[str, Any],
    executable: Path | None,
) -> dict[str, Any]:
    report_path = directory / "report.json"
    output = directory / "cleaned"
    if report_path.is_file() and output.is_dir():
        report = json.loads(report_path.read_text())
        if all(
            (output / s["file"]).is_file() and checksum(output / s["file"]) == s["sha256"]
            for s in report["symbols"]
        ):
            return report
    # Only this import's own unfinished work is ever removed.
    for leftover in directory.glob(".clean-*"):
        shutil.rmtree(leftover)
    shutil.rmtree(output, ignore_errors=True)
    report = cleaner.clean(paths, original, answers, output, executable=executable)
    write_job(report_path, report, replace_existing=True)
    return report


class StepFailed(FinThesisError):
    def __init__(self, step: str, import_id: str, error: Exception) -> None:
        self.step, self.import_id, self.error = step, import_id, error
        super().__init__(f"{step}: {error}")


async def apply(
    paths: ProjectPaths,
    request: AddRequest,
    *,
    progress: Progress = lambda _: None,
    executable: Path | None = None,
) -> dict[str, Any]:
    """Run every step. Datasets appear only after all of them have passed."""
    source = source_file(paths, request.file)
    digest = await asyncio.to_thread(checksum, source)
    identifier = import_id(digest, request)
    directory = root(paths) / identifier
    directory.mkdir(parents=True, exist_ok=True)
    step = "clean"

    def begin(name: str) -> None:
        nonlocal step
        step = name
        progress(name)

    try:
        begin("clean")
        answers = dict(request.answers)
        if answers.get("symbol_source", "single") != "single":
            answers["symbols"] = sorted(m.file_symbol for m in request.markets)
        original = await asyncio.to_thread(keep_original, source, directory, digest)
        report = await asyncio.to_thread(_cleaned, paths, directory, original, answers, executable)
        write_job(
            directory / "request.json", request.model_dump(mode="json"), replace_existing=True
        )
        (directory / "answers.toml").write_text(dumps(plain(answers)))
        outputs = {s["symbol"]: s for s in report["symbols"]}
        missing = [m.file_symbol for m in request.markets if m.file_symbol not in outputs]
        if missing:
            raise FinThesisError(f"The file has no rows for {', '.join(missing) or 'this market'}.")

        begin("exchange")
        dsn = database_dsn(paths.root)
        async with database_connection(dsn) as c:
            found = await rows(
                c, "SELECT name FROM catalog_exchanges WHERE code=?", (request.exchange.code,)
            )
            if not found:
                await add(c, Exchange(**request.exchange.model_dump()))

            begin("instrument")
            for market in request.markets:
                await _instrument(c, request, market)

            begin("rules")
            for market in request.markets:
                if market.rules is not None:
                    await add(
                        c,
                        Specification(
                            instrument=_reference(request, market),
                            **market.rules.model_dump(exclude_none=True),
                        ),
                    )

        begin("layout")
        kind = str(request.answers["data"])
        chosen: list[tuple[Market, str, str]] = []
        for market in request.markets:
            quantity = await _quantity(paths, request, market, outputs[market.file_symbol])
            profile_id, text = layout.build(
                exchange=request.exchange.code,
                instrument_type=market.instrument.instrument_type,
                market_category=market.instrument.market_category,
                kind=kind,
                quantity=quantity,
                with_id=report["with_trade_id"] and kind == "trades",
                with_receive=report["with_receive_time"],
            )
            draft = directory / "layout" / f"{profile_id}.toml"
            draft.parent.mkdir(parents=True, exist_ok=True)
            draft.write_text(text)
            await profiles.register(paths, profile_id, draft)
            chosen.append((market, profile_id, quantity))

        begin("register")
        archive_ids: list[int] = []
        provenance = f"Added with FinThesis Add data. {request.source.origin}"
        key = (
            "added-"
            + hashlib.sha256(
                json.dumps([request.source.provider, request.source.product, provenance]).encode()
            ).hexdigest()[:16]
        )
        for index, (market, profile_id, _) in enumerate(chosen):
            output = outputs[market.file_symbol]
            start, end = period(output["first_ns"], output["last_ns"])
            recipe = directory / "registration" / f"{index}.toml"
            recipe.parent.mkdir(parents=True, exist_ok=True)
            recipe.write_text(
                dumps(
                    {
                        "registration": {"version": 1, "name": f"add-data-{identifier}"},
                        "source": {
                            "key": key,
                            "root": str(root(paths)),
                            "provider": request.source.provider,
                            "product": request.source.product,
                            "provenance": provenance,
                            "kind": "other",
                        },
                        "coverage": {"start": start, "end": end},
                        "inputs": [
                            {
                                "instrument": _reference(request, market),
                                "profile": profile_id,
                                "content": kind,
                                "files": [f"{identifier}/cleaned/{output['file']}"],
                                "added_data": plain(
                                    {
                                        "import_id": identifier,
                                        "original_name": source.name,
                                        "original_path": str(original.relative_to(paths.data_root)),
                                        "original_sha256": report["source_sha256"],
                                        "cleaned_sha256": output["sha256"],
                                        "cleaner_version": report["version"],
                                        "answers": report["answers"],
                                        "skipped_rows": report["skipped"],
                                        "skip_reasons": [
                                            {"reason": r["reason"], "count": r["count"]}
                                            for r in report["skip_reasons"]
                                        ],
                                        "completeness": "not claimed",
                                    }
                                ),
                            }
                        ],
                    }
                )
            )
            registered = await registration.apply(paths, recipe)
            archive_ids.extend(int(copy["local_archive_id"]) for copy in registered["copies"])

        begin("normalize")
        normalized = await _normalize(paths, archive_ids, executable)
        remember(paths, request)
    except Exception as error:
        write_job(
            directory / "status.json",
            {"status": "failed", "step": step, "message": str(error)},
            replace_existing=True,
        )
        raise StepFailed(step, identifier, error) from error

    result: dict[str, object] = {
        "status": "complete",
        "import_id": identifier,
        "archive_ids": archive_ids,
        "layouts": [profile_id for _, profile_id, _ in chosen],
        "normalize": normalized,
    }
    write_job(directory / "status.json", result, replace_existing=True)
    return result


def _reference(request: AddRequest, market: Market) -> str:
    i = market.instrument
    return f"{request.exchange.code}.{i.instrument_type}.{i.market_category}.{i.symbol}"


async def _instrument(c: Any, request: AddRequest, market: Market) -> None:
    i = market.instrument
    found = await rows(
        c,
        """SELECT i.id FROM catalog_instruments i JOIN catalog_exchanges e ON e.id=i.exchange_id
        WHERE (e.code,i.instrument_type,i.market_category,i.symbol)=(?,?,?,?)""",
        (request.exchange.code, i.instrument_type, i.market_category, i.symbol),
    )
    if found:
        return
    if not i.base_asset or not i.quote_asset:
        raise FinThesisError(f"Give the base and currency of {i.symbol}.")
    await add(
        c,
        CatalogInstrument(
            exchange=request.exchange.code,
            **i.model_dump(exclude_none=True),
        ),
    )


async def _quantity(
    paths: ProjectPaths, request: AddRequest, market: Market, output: dict[str, Any]
) -> str:
    """The size unit comes from the rules that cover these dates."""
    i = market.instrument
    known = await status(
        paths,
        request.exchange.code,
        i.instrument_type,
        i.market_category,
        i.symbol,
        output["first_ns"],
        output["last_ns"],
    )
    if known["rules"] is None:
        raise FinThesisError(
            f"There are no rules for {i.symbol} covering every date in the file. "
            "Widen the valid dates."
        )
    return str(known["rules"]["quantity_type"])


def _engine_reasons(result: dict[str, Any]) -> list[str]:
    """What the Engine itself said about the jobs that failed."""
    try:
        report = json.loads(Path(str(result["engine_result_path"])).read_text())
        return sorted({str(j["failure"]["message"]) for j in report["jobs"] if j.get("failure")})
    except (KeyError, TypeError, OSError, ValueError):
        return []


async def _normalize(
    paths: ProjectPaths, archive_ids: list[int], executable: Path | None
) -> dict[str, Any]:
    from forge.historical.normalization.batch import inspect_exact_archives, prepare_batch
    from forge.historical.normalization.config import ExactRecipe
    from forge.historical.normalization.execution import execute_async

    registry, entries = await inspect_exact_archives(paths, tuple(archive_ids))
    recipe = ExactRecipe.model_validate(
        {
            "registry_id": registry,
            "archive_pins": [{k: v for k, v in e.items() if k != "source"} for e in entries],
        }
    )
    prepared = await prepare_batch(paths, recipe, executable=executable)
    if prepared.get("engine_execution_skipped"):
        return prepared
    if prepared.get("status") != "prepared":
        requests = cast("list[dict[str, Any]]", prepared.get("requests", []))
        reasons = [d.get("reason") for r in requests for d in r.get("diagnostics", [])]
        refused = str(prepared.get("validation_error") or "").strip()
        raise FinThesisError(
            "; ".join(str(r) for r in reasons) or refused or "Normalization could not start."
        )
    result = await execute_async(
        paths,
        Path(str(prepared["batch_path"])),
        executable=executable,
        standalone=True,
    )
    if result.get("status") != "complete":
        raise FinThesisError(
            "; ".join(_engine_reasons(result))
            or str(result.get("error") or f"Normalization {result.get('status')}.")
        )
    return result
