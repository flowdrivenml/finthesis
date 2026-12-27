"""Studio adapters for managed Engine builds and guarded registry administration."""

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, cast
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.application.actions import BY_KEY
from forge.application.controller import Controller
from forge.historical.engine import managed
from forge.shared.database import backup, migrations, status
from forge.shared.database.connection import database_dsn, selected_registry_id
from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipError, WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import admin_dataset, admin_maintenance, admin_runs
from forge.studio.admin_reviews import AdminApproval, AdminResult, AdminReview, Input, Reviews


class Build(Input):
    target: Literal["normalize", "merge", "convert", "spectra", "paper"]
    offline: bool = False
    jobs: Annotated[int, Field(ge=1, le=128)] | None = None


class Restore(Input):
    backup_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class DatabaseInfo(Input):
    registry: str
    applied: list[int]
    pending: list[int]
    missing: list[str]
    testing: bool


def backup_digest(source: Path, registry: str) -> str:
    manifest = source / "manifest.json"
    if (
        source.resolve() != source
        or (source / "configuration").is_symlink()
        or manifest.is_symlink()
        or not manifest.is_file()
        or manifest.stat().st_size > 16 * 1024 * 1024
        or not (source / "registry.sqlite3").is_file()
        or (source / "registry.sqlite3").is_symlink()
    ):
        raise HTTPException(409, "Choose a managed Studio backup from this checkout.")
    try:
        data = json.loads(manifest.read_bytes())
        if (
            not isinstance(data, dict)
            or cast(dict[str, object], data).get("registry_id") != registry
        ):
            raise HTTPException(409, "Backup belongs to a different registry.")
    except ValueError as exc:
        raise HTTPException(409, "Backup manifest unreadable.") from exc
    return backup.digest(manifest)


def changes(sql: str) -> str:
    """Name what a migration touches, in words."""
    sql = re.sub(r"--[^\n]*", "", sql)
    found: list[str] = []
    for verb, pattern in (
        ("Adds tables", r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)"),
        ("Changes tables", r"ALTER TABLE (\w+)"),
        ("Removes tables", r"DROP TABLE (?:IF EXISTS )?(\w+)"),
    ):
        if names := list(dict.fromkeys(re.findall(pattern, sql))):
            found.append(f"{verb}: {', '.join(names)}")
    return ". ".join(found) or "Updates indexes, views or reference rows"


def update_database(context: ApplicationContext, copy_first: bool) -> AdminResult:
    """Back up, check the copy, then migrate as one transaction."""
    paths = context.paths
    saved = ""
    if copy_first:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        folder = paths.root / "data" / "backups" / f"before-update-{stamp}-{uuid4().hex[:6]}"
        try:
            copy = backup.backup_before_update(
                Path(database_dsn(paths.root)), folder, testing=context.testing
            )
        except (FinThesisError, OSError) as error:
            raise HTTPException(
                409, "The backup failed, so your database was not changed. Check free disk space."
            ) from error
        saved = str(copy)
    try:
        migrations.migrate_database(project_root=paths.root, testing=context.testing)
    except FinThesisError as error:
        kept = f" Your backup is kept in {Path(saved).relative_to(paths.root)}." if saved else ""
        raise HTTPException(
            409, "The update failed and was not applied. Nothing else was changed." + kept
        ) from error
    name = "Testing" if context.testing else "Production"
    return AdminResult(
        message=f"{name} registry migrated. Restart Studio to reconnect.",
        rows=[{"Backup": saved}] if saved else [],
    )


def router(context: ApplicationContext, owner: Controller) -> APIRouter:
    api = APIRouter(prefix="/admin")
    paths = context.paths
    reviews = Reviews()
    # Migration alone is available before normal registry pinning is possible.
    migrations_only = Reviews()
    api.include_router(admin_runs.router(context, reviews))
    api.include_router(admin_dataset.router(context))
    api.include_router(admin_maintenance.router(context, reviews))

    def inspect() -> status.DatabaseStatus:
        try:
            return status.inspect_database(project_root=paths.root, testing=context.testing)
        except status.DatabaseInspectionError as error:
            raise HTTPException(409, str(error)) from error

    try:
        initial = status.inspect_database(
            project_root=paths.root, testing=context.testing
        ).database_id
    except status.DatabaseInspectionError:
        # Studio still starts, so that it can say what is wrong.
        initial = None

    @api.get("/database")
    def database() -> DatabaseInfo:
        state = inspect()
        if state.database_id != initial:
            raise HTTPException(409, "Registry changed. Restart Studio.")
        return DatabaseInfo(
            registry=state.database_id or "Uninitialized",
            applied=list(state.applied),
            pending=list(state.pending),
            missing=list(state.missing_schemas),
            testing=context.testing,
        )

    @api.post("/migrate/preview")
    def migrate() -> AdminReview:
        current = database()
        # Production is only ever updated, never set up, from here.
        if not context.testing and not (current.pending and current.applied):
            raise HTTPException(403, "There is no Production update to review.")
        if not current.pending:
            raise HTTPException(409, "No pending migrations.")
        name = "testing" if context.testing else "production"
        available = {m.version: m for m in migrations.load_migrations()}

        def apply() -> AdminResult:
            try:
                with WorkspaceOwnership(paths):
                    if database() != current:
                        raise HTTPException(409, "Migration state changed. Review again.")
                    return update_database(context, bool(current.applied))
            except OwnershipError as error:
                raise HTTPException(
                    409, "Another task is using the workspace. Nothing was changed. Try again."
                ) from error

        async def run() -> AdminResult:
            return await asyncio.to_thread(apply)

        first = (
            "A backup is made in data/backups and checked first. If that fails, nothing changes. "
            if current.applied
            else ""
        )
        return migrations_only.register(
            AdminReview(
                registry=current.registry,
                target=f"migrate {name}",
                rows=[
                    {
                        "Migration": str(version),
                        "Name": available[version].name,
                        "Changes": changes(available[version].sql),
                    }
                    for version in current.pending
                ],
                effect=first
                + "Apply the pending SQLite migrations as one batch. Restart Studio after migration.",
            ),
            run,
        )

    @api.post("/migrate/confirm")
    async def confirm_migration(request: AdminApproval) -> AdminResult:
        current = await asyncio.to_thread(database)
        return await migrations_only.confirm(request, current.registry)

    @api.post("/restore/preview")
    async def restore(request: Restore) -> AdminReview:
        if not context.testing:
            raise HTTPException(403, "Restore requires Testing.")
        source = paths.root / "data" / "backups" / request.backup_id
        registry = await selected_registry_id(paths.root)
        digest = await asyncio.to_thread(backup_digest, source, registry)
        destination = f"finthesis_restore_{uuid4().hex[:12]}"

        def apply() -> AdminResult:
            with WorkspaceOwnership(paths):
                if backup_digest(source, registry) != digest:
                    raise HTTPException(409, "Backup changed. Review again.")
                backup.restore(database_dsn(paths.root), source, destination)
            return AdminResult(
                message=f"Restored a separate registry as {destination}.sqlite3. The active database is unchanged."
            )

        async def run() -> AdminResult:
            return await asyncio.to_thread(apply)

        return reviews.register(
            AdminReview(
                registry=registry,
                target=destination,
                rows=[{"Backup": request.backup_id, "Manifest SHA-256": digest}],
                effect="Verify the archive and configuration, then restore SQLite to a new disposable database. Configuration, datasets and runs remain in place.",
            ),
            run,
        )

    @api.post("/build/preview")
    async def build(request: Build) -> AdminReview:
        registry = await selected_registry_id(paths.root)
        target = managed.select(request.target)[0]

        def plan() -> dict[str, object]:
            return managed.plan(paths, target, offline=request.offline, jobs=request.jobs)

        original = await asyncio.to_thread(plan)
        if original["missing_prerequisites"]:
            raise HTTPException(409, "Install the Rust toolchain before building.")

        async def launch() -> AdminResult:
            if await asyncio.to_thread(plan) != original:
                raise HTTPException(409, "Toolchain settings changed. Review again.")
            if owner.active():
                raise HTTPException(409, "Wait for the active operation in Runs.")
            owner.registry_identity = registry
            owner.launch(
                BY_KEY["engine build"],
                {
                    "reference": request.target,
                    "offline": request.offline,
                    "jobs": str(request.jobs or ""),
                },
            )
            return AdminResult(message="Build started. Follow progress or cancel in Runs.")

        return reviews.register(
            AdminReview(
                registry=registry,
                target=f"build {request.target}",
                rows=[
                    {
                        "Target": target.name,
                        "Package": target.package,
                        "Binary": target.binary,
                        "Jobs": str(request.jobs or "Cargo default"),
                        "Offline": str(request.offline),
                    }
                ],
                effect="Build the locked release from this checkout and replace its managed executable for all registries. Only build trusted sources.",
            ),
            launch,
        )

    @api.post("/confirm")
    async def confirm(request: AdminApproval) -> AdminResult:
        if owner.active():
            raise HTTPException(409, "Wait for the active operation in Runs.")
        return await reviews.confirm(request, await selected_registry_id(paths.root))

    return api
