"""Review local source bindings. Execution stays in the shared workflow controller."""

import hashlib
import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.catalog import service as catalogue
from forge.catalog.models import reference
from forge.historical.archives.config import AcquisitionInterval
from forge.historical.archives.storage.files import disk
from forge.historical.authoring import publish_new
from forge.historical.imports.formats import sample
from forge.historical.imports.models import HistoricalSpecs, ImportConfig, freeze_inputs
from forge.historical.registration import service
from forge.historical.registration.models import Recipe, recipe_path
from forge.shared.config.toml import dumps
from forge.shared.database.connection import database_connection, database_dsn, selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import operation_recipes as recipes

type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Label = Annotated[str, Field(min_length=1, max_length=180)]
_SUFFIXES = {
    ".csv",
    ".json",
    ".jsonl",
    ".ndjson",
    ".tsv",
    ".txt",
    ".parquet",
    ".xlsx",
    ".zip",
    ".gz",
    ".zst",
}


class Recording(BaseModel):
    key: str
    name: str
    size: str


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str = "inbox"
    file: Digest
    member: str | None = Field(default=None, max_length=512)
    header: bool | None = None


class Sources(BaseModel):
    folders: dict[str, str]
    recordings: list[Recording]
    instruments: list[str]


class Declaration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    family: Literal["import", "registration"]
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")
    folder: str = "inbox"
    files: list[Digest] = Field(min_length=1, max_length=32)
    instrument: Label
    content: Literal["trades", "depth"]
    kind: Literal["recording", "purchased", "other"]
    specifications: HistoricalSpecs | None = None
    provider: Label | None = None
    product: Label | None = None
    provenance: Label | None = None
    start: Label | None = None
    end: Label | None = None


class Confirmation(Declaration):
    digest: Digest


class Plan(BaseModel):
    digest: str
    text: str
    total_bytes: str
    registry: str
    profile_fingerprint: str | None
    specification_fingerprint: str | None


def _folders(paths: ProjectPaths) -> dict[str, Path]:
    folders = {"inbox": paths.root / ".recordings"}
    for raw in os.environ.get("FINTHESIS_RECORDING_ROOTS", "").split(os.pathsep):
        path = Path(raw).expanduser()
        if (
            raw
            and path.is_absolute()
            and path.parent != path
            and path.resolve() == path
            and path.is_dir()
            and not recipes.SENSITIVE.search(raw)
        ):
            folders[hashlib.sha256(str(path).encode()).hexdigest()] = path
    return folders


def _folder(paths: ProjectPaths, key: str) -> Path:
    folder = _folders(paths).get(key)
    if folder is None:
        raise HTTPException(409, "Choose a recording directory authorized at Studio startup.")
    return folder


def _recordings(paths: ProjectPaths, key: str = "inbox") -> list[Recording]:
    folder = _folder(paths, key)
    try:
        fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise HTTPException(409, "Use a regular .recordings directory in the checkout.") from exc
    entries: list[Recording] = []
    try:
        with os.scandir(fd) as files:
            for index, file in enumerate(files):
                if index >= 1024:
                    raise HTTPException(
                        413, "For more than 1,024 entries, create a managed recipe locally."
                    )
                if (
                    not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,199}", file.name)
                    or Path(file.name).suffix.lower() not in _SUFFIXES
                    or recipes.SENSITIVE.search(file.name)
                ):
                    continue
                metadata = file.stat(follow_symlinks=False)
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    continue
                identity = [
                    key,
                    file.name,
                    metadata.st_dev,
                    metadata.st_ino,
                    metadata.st_size,
                    metadata.st_mtime_ns,
                    metadata.st_ctime_ns,
                ]
                entries.append(
                    Recording(
                        key=hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
                        name=file.name,
                        size=str(metadata.st_size),
                    )
                )
    finally:
        os.close(fd)
    return sorted(entries, key=lambda entry: entry.name)


def resolve_recordings(
    paths: ProjectPaths, folder: str, keys: list[str]
) -> tuple[Path, list[Recording]]:
    files = {entry.key: entry for entry in _recordings(paths, folder)}
    if len(set(keys)) != len(keys) or set(keys) - files.keys():
        raise HTTPException(409, "Recording selection changed. Refresh files and select again.")
    return _folder(paths, folder), [files[key] for key in keys]


def _select(paths: ProjectPaths, request: Declaration) -> list[Recording]:
    return resolve_recordings(paths, request.folder, request.files)[1]


def _config(paths: ProjectPaths, request: Declaration, names: list[str]) -> ImportConfig | Recipe:
    try:
        identity = reference(request.instrument)
    except ValueError as exc:
        raise HTTPException(
            422, "Use a real exchange.instrument_type.market_category.symbol."
        ) from exc
    interval = None
    if request.family == "registration" or request.start or request.end:
        try:
            interval = AcquisitionInterval(
                start=datetime.fromisoformat(request.start or ""),
                end=datetime.fromisoformat(request.end or ""),
            )
        except ValueError as exc:
            raise HTTPException(422, "Supply increasing coverage bounds with UTC offsets.") from exc
    if request.family == "import":
        if request.provider or request.product or request.provenance:
            raise HTTPException(422, "Use Registration to declare provider and product.")
        return ImportConfig(
            source_key=request.name,
            root=str(_folder(paths, request.folder)),
            files=names,
            data_type="trades" if request.content == "trades" else "order_book_l2",
            source_kind=request.kind,
            identity=identity,
            interval=interval,
            specifications=request.specifications,
        )
    if request.specifications:
        raise HTTPException(422, "Registration uses the applicable catalogue specification.")
    if not request.provider or not request.product or not request.provenance:
        raise HTTPException(422, "Declare the provider, product and provenance.")
    profile = f"{identity.exchange}.{identity.instrument_type}.{identity.market_category}.{request.content}"
    return Recipe.model_validate(
        {
            "registration": {"version": 1, "name": request.name},
            "source": {
                "root": ".recordings"
                if request.folder == "inbox"
                else str(_folder(paths, request.folder)),
                "key": request.name,
                "kind": request.kind,
                "provider": request.provider,
                "product": request.product,
                "provenance": request.provenance,
            },
            "coverage": interval,
            "inputs": [
                {
                    "instrument": request.instrument,
                    "profile": profile,
                    "content": request.content,
                    "files": names,
                }
            ],
        }
    )


def _destination(paths: ProjectPaths, request: Declaration) -> Path:
    source = recipes.read_source(paths, request.family, request.name, create=True)
    if request.family == "registration" and recipe_path(paths, request.name) != source.path:
        raise HTTPException(409, "Resolve the local registration library before saving.")
    return source.path


async def _review(ctx: ApplicationContext, request: Declaration) -> Plan:
    paths = ctx.paths
    try:
        await disk(_destination, paths, request)
        files = await disk(_select, paths, request)
        config = _config(paths, request, [file.name for file in files])
        text = dumps(config.model_dump(exclude_none=True))
        recipes.validate_edit(request.family, text)
        registry = await selected_registry_id(paths.root)
        profile = specification = None
        if isinstance(config, Recipe):
            result = await service.validate(config, paths)
            binding = result["bindings"][0]
            profile = binding["profile_fingerprint"]
            specification = binding["specification_fingerprint"]
        else:
            if config.specifications is None:
                async with database_connection(database_dsn(paths.root)) as connection:
                    try:
                        await catalogue.instrument(connection, config.identity)
                    except FinThesisError as exc:
                        raise HTTPException(
                            422,
                            "Choose a catalogue instrument or supply explicit specifications for a raw import.",
                        ) from exc
            await disk(freeze_inputs, config)
        await disk(_select, paths, request)
        digest = hashlib.sha256(
            json.dumps(
                [text, request.name, registry, ctx.testing, request.files, profile, specification]
            ).encode()
        ).hexdigest()
        return Plan(
            digest=digest,
            text=text,
            total_bytes=str(sum(int(file.size) for file in files)),
            registry=registry,
            profile_fingerprint=profile,
            specification_fingerprint=specification,
        )
    except (OSError, ValueError, FinThesisError) as exc:
        raise HTTPException(
            422,
            "Check the source, catalogue identity, coverage, historical specifications and installed profile. Registration requires a compatible recording sample.",
        ) from exc


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()

    @api.get("/imports/sources")
    async def sources(folder: str = "inbox") -> Sources:
        async with database_connection(database_dsn(context.paths.root)) as connection:
            page = await catalogue.browse(connection, "instrument", None, limit=100)
        instruments = [
            ".".join(
                (item["exchange"], item["instrument_type"], item["market_category"], item["symbol"])
            )
            for item in page["instruments"]
        ]
        return Sources(
            folders={key: path.name for key, path in (await disk(_folders, context.paths)).items()},
            recordings=await disk(_recordings, context.paths, folder),
            instruments=instruments,
        )

    @api.post("/imports/sample")
    async def inspect(body: Sample) -> dict[str, object]:
        def read() -> dict[str, object]:
            paths = context.paths

            def filename() -> Path:
                for file in _recordings(paths, body.folder):
                    if file.key == body.file:
                        return _folder(paths, body.folder) / file.name
                raise HTTPException(409, "Recording changed. Refresh files and select again.")

            path = filename()
            result = sample(path, body.member, body.header)
            if filename() != path:
                raise HTTPException(409, "Source changed. Refresh before sampling again.")
            text = json.dumps(result, ensure_ascii=False)
            if (
                len(text) > 65536
                or recipes.SENSITIVE.search(text)
                or safe_text(text, multiline=True) != text
            ):
                raise HTTPException(
                    422, "Inspect this large or potentially private sample locally."
                )
            return result

        return await disk(read)

    @api.post("/imports/review")
    async def review(request: Declaration) -> Plan:
        return await _review(context, request)

    @api.post("/imports/save")
    async def save(request: Confirmation) -> dict[str, str]:
        def publish(text: str) -> None:
            _select(context.paths, request)
            publish_new(_destination(context.paths, request), text)

        try:
            with WorkspaceOwnership(context.paths):
                plan = await _review(context, request)
                if plan.digest != request.digest:
                    raise HTTPException(409, "The reviewed binding changed. Review again.")
                await disk(publish, plan.text)
                return {"name": request.name}
        except (OSError, FinThesisError) as exc:
            raise HTTPException(
                409, "Workspace busy or recipe already exists. Review again."
            ) from exc

    return api
