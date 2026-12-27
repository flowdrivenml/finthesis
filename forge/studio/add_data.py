"""The Add data page. The browser sends the file once; everything else stays local."""

# The folder allow-list and dataset row keys are Studio's own.
# pyright: reportPrivateUsage=false
import asyncio
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from forge.catalog import service as catalogue
from forge.datasets import workspace_inventory
from forge.historical.added import cleaner, service
from forge.historical.added.models import AddRequest, symbol_for
from forge.historical.archives.storage.files import disk
from forge.shared.config.toml import dumps
from forge.shared.database.connection import database_connection, database_dsn, selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import datasets
from forge.studio import operation_recipes as recipes
from forge.studio.imports import _folder, _folders

UPLOAD_LIMIT = 200 * 1024**3
_NAME = re.compile(r"[^\x00-\x1f/\\]{1,200}")


class FileRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Either an uploaded file or one in a folder allowed at startup.
    upload: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")
    folder: str | None = None
    name: str | None = Field(default=None, max_length=200)


class FolderFile(BaseModel):
    name: str
    size: str


class Folders(BaseModel):
    folders: dict[str, str]
    files: list[FolderFile]


class Uploaded(BaseModel):
    upload: str
    name: str
    size: str


class Inspect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: FileRef
    data: Literal["trades", "depth"] | None = None
    answers: dict[str, Any] | None = None


def exact_times(result: dict[str, Any]) -> None:
    """Nanoseconds are too large for a browser number, so send them as text."""
    measured = cast("dict[str, Any]", result.get("measured") or {})
    for symbol in cast("list[dict[str, Any]]", measured.get("symbols", [])):
        for item in (symbol, *cast("list[dict[str, Any]]", symbol.get("gaps", []))):
            for key in ("first_ns", "last_ns", "from_ns", "to_ns"):
                if item.get(key) is not None:
                    item[key] = str(item[key])
    if result.get("statistics_range"):
        result["statistics_range"] = [str(v) for v in result["statistics_range"]]


class MarketQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exchange: str = Field(max_length=32)
    instrument_type: str = Field(max_length=16)
    market_category: str = Field(max_length=16)
    symbol: str = Field(max_length=64)
    first_ns: int | None = None
    last_ns: int | None = None


class Known(BaseModel):
    exchanges: dict[str, str]
    instruments: list[str]


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: FileRef
    request: dict[str, Any]


class Job(BaseModel):
    id: str
    status: Literal["running", "complete", "failed"]
    step: str
    steps: list[str]
    message: str | None = None
    # Where the new data is shown, one key per market.
    datasets: list[str] = Field(default_factory=list)


def _uploads(context: ApplicationContext) -> Path:
    return service.root(context.paths) / ".uploads"


def resolve(context: ApplicationContext, reference: FileRef) -> Path:
    paths = context.paths
    if reference.upload:
        directory = _uploads(context) / reference.upload
        files = list(directory.iterdir()) if directory.is_dir() else []
        if len(files) != 1 or files[0].is_symlink():
            raise HTTPException(409, "The uploaded file is gone. Choose it again.")
        return files[0]
    if not reference.folder or not reference.name or Path(reference.name).name != reference.name:
        raise HTTPException(422, "Choose a file.")
    path = _folder(paths, reference.folder) / reference.name
    if path.is_symlink() or not path.is_file() or recipes.SENSITIVE.search(reference.name):
        raise HTTPException(409, "The file changed. Refresh the folder and choose it again.")
    return path


def _files(context: ApplicationContext, key: str) -> list[FolderFile]:
    folder = _folder(context.paths, key)
    if not folder.is_dir() or folder.is_symlink():
        return []
    found: list[FolderFile] = []
    with os.scandir(folder) as entries:
        for index, entry in enumerate(entries):
            if index >= 5000 or len(found) >= 500:
                break
            if (
                entry.name.startswith(".")
                or not entry.is_file(follow_symlinks=False)
                or recipes.SENSITIVE.search(entry.name)
            ):
                continue
            found.append(FolderFile(name=entry.name, size=str(entry.stat().st_size)))
    return sorted(found, key=lambda f: f.name)


def _explain(error: Exception) -> dict[str, Any]:
    if isinstance(error, cleaner.CleanError):
        return {"problem": error.document()}
    raise HTTPException(422, str(error)) from error


async def _dataset_keys(context: ApplicationContext, request: AddRequest) -> list[str]:
    registry = await selected_registry_id(context.paths.root)
    keys: list[str] = []
    for market in request.markets:
        symbol = market.instrument.symbol
        found, _ = await workspace_inventory.stage_page(context.paths, "Normalized", 0, symbol)
        for row in found:
            if row.get("exchange") == request.exchange.code and row.get("symbol") == symbol:
                keys.append(datasets._row("Normalized", row, registry).key)
                break
    return keys


def router(context: ApplicationContext, jobs: dict[str, Job] | None = None) -> APIRouter:
    api = APIRouter()
    jobs = {} if jobs is None else jobs
    tasks: set[asyncio.Task[None]] = set()

    @api.get("/add/folders")
    async def folders(folder: str = "inbox") -> Folders:
        return Folders(
            folders={key: path.name for key, path in (await disk(_folders, context.paths)).items()},
            files=await disk(_files, context, folder),
        )

    @api.post("/add/upload")
    async def upload(request: Request, name: str) -> Uploaded:
        if not _NAME.fullmatch(name) or name in {".", ".."} or name.startswith("."):
            raise HTTPException(422, "Rename the file and choose it again.")
        length = int(request.headers.get("content-length", "0"))
        root = _uploads(context)
        root.mkdir(parents=True, exist_ok=True)
        # Uploads are our own temporary copies; abandoned ones expire after a day.
        for stale in root.iterdir():
            if stale.stat().st_mtime < time.time() - 86400:
                shutil.rmtree(stale, ignore_errors=True)
        # The upload and the kept original both need room.
        if shutil.disk_usage(root).free < 2 * length + 1024**3:
            raise HTTPException(
                413, "There is not enough free disk space. Pick the file from an allowed folder."
            )
        identifier = secrets.token_hex(12)
        directory = root / identifier
        directory.mkdir()
        size = 0
        try:
            with (directory / name).open("xb") as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    await asyncio.to_thread(output.write, chunk)
            if size != length:
                raise HTTPException(422, "The upload stopped early. Choose the file again.")
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return Uploaded(upload=identifier, name=name, size=str(size))

    @api.post("/add/inspect")
    async def inspect(body: Inspect) -> dict[str, Any]:
        path = resolve(context, body.file)
        try:
            result = await disk(
                service.inspect, context.paths, str(path), answers=body.answers, data=body.data
            )
        except FinThesisError as error:
            return _explain(error)
        exact_times(result)
        result["answers_toml"] = dumps(service.plain(result["answers"]))
        return result

    @api.get("/add/known")
    async def known() -> Known:
        async with database_connection(database_dsn(context.paths.root)) as connection:
            exchanges = await catalogue.rows(
                connection, "SELECT code,name FROM catalog_exchanges ORDER BY code"
            )
            found = await catalogue.browse(connection, "instrument", None, limit=1000)
        return Known(
            exchanges={e["code"]: e["name"] for e in exchanges},
            instruments=[
                ".".join((i["exchange"], i["instrument_type"], i["market_category"], i["symbol"]))
                for i in found["instruments"]
            ],
        )

    @api.post("/add/market")
    async def market(body: MarketQuery) -> dict[str, Any]:
        result = await service.status(
            context.paths,
            body.exchange,
            body.instrument_type,
            body.market_category,
            body.symbol,
            body.first_ns,
            body.last_ns,
        )
        rules = result["rules"]
        if rules:
            result["rules"] = {
                key: str(rules[key]) if rules.get(key) is not None else None
                for key in ("quantity_type", "tick_size", "qty_step", "valid_from", "valid_to")
            }
        return result

    @api.post("/add/symbols")
    async def symbols(body: list[str]) -> list[str]:
        return [symbol_for(value) for value in body[:200]]

    @api.post("/add/toml")
    async def toml(body: dict[str, Any]) -> str:
        """Everything that would be saved, as readable TOML for Advanced."""
        try:
            return dumps(service.plain(body))
        except (TypeError, ValueError) as error:
            raise HTTPException(422, "These values cannot be written as TOML.") from error

    @api.post("/add/run")
    async def run(body: Run) -> Job:
        if any(job.status == "running" for job in jobs.values()):
            raise HTTPException(409, "Another file is being added. Wait for it to finish.")
        path = resolve(context, body.file)
        try:
            # JSON mode, so dates written as text are accepted by the strict model.
            request = AddRequest.model_validate_json(
                json.dumps({**body.request, "file": str(path)})
            )
        except ValueError as error:
            detail = "; ".join(line.strip() for line in str(error).splitlines()[1:3])
            raise HTTPException(422, detail) from error
        job = Job(
            id=secrets.token_hex(8), status="running", step="clean", steps=list(service.STEPS)
        )
        jobs[job.id] = job

        def progress(step: str) -> None:
            job.step = step

        async def work() -> None:
            try:
                with WorkspaceOwnership(context.paths):
                    await service.apply(context.paths, request, progress=progress)
                job.datasets = await _dataset_keys(context, request)
                job.status = "complete"
                if body.file.upload:
                    # The import keeps its own unchanged copy of the original.
                    await disk(shutil.rmtree, _uploads(context) / body.file.upload, True)
            except service.StepFailed as error:
                job.step, job.message = error.step, str(error.error)
                job.status = "failed"
            except Exception as error:
                job.message, job.status = str(error), "failed"
            finally:
                if job.status == "running":
                    job.message = "Studio stopped before this finished. Add the file again."
                    job.status = "failed"

        task = asyncio.create_task(work())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return job

    @api.get("/add/jobs/{identifier}")
    async def job(identifier: str) -> Job:
        if identifier not in jobs:
            raise HTTPException(404, "Studio restarted. Add the file again; finished steps remain.")
        return jobs[identifier]

    return api
