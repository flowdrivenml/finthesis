"""Studio adapters for research environments and reviewed uv package plans."""

import threading
from collections.abc import Generator
from contextlib import contextmanager, suppress
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments import package_index
from forge.lab.environments import planning as package_planning
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import lab


class RequestData(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackageChange(RequestData):
    packages: list[Annotated[str, Field(min_length=1, max_length=192)]] = Field(
        default_factory=list[str], max_length=128
    )
    offline: bool = False


class PackagePlanRequest(RequestData):
    requirements: list[Annotated[str, Field(min_length=1, max_length=192)]] = Field(
        default_factory=list[str], max_length=128
    )
    remove: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list[str], max_length=128
    )
    upgrade: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list[str], max_length=128
    )
    unconstrain: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list[str], max_length=128
    )
    offline: bool = False


class PackagePlanApply(RequestData):
    plan_id: str = Field(min_length=16, max_length=128)


class EnvironmentCreation(PackageChange):
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    python: str = "3.13"
    lock: env.Lock | None = None


class Deletion(RequestData):
    confirm: str = Field(max_length=64)


class Assignment(RequestData):
    project: UUID
    environment: str = Field(max_length=36)
    notebook: str | None = Field(default=None, max_length=256)


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/environments")
    paths = context.paths
    busy = threading.Lock()
    stage: str | None = None

    def progress(label: str) -> None:
        nonlocal stage
        stage = label

    @contextmanager
    def operation() -> Generator[None]:
        nonlocal stage
        if not busy.acquire(blocking=False):
            raise FinThesisError("Another package operation is running.")
        try:
            progress("Checking the managed environment")
            yield
        finally:
            stage = None
            busy.release()

    def session_label(label: str, project: str | None, notebook: object, state: str) -> str:
        """Name a blocking session the way the user knows it."""
        name = project or "unknown project"
        if project:
            with suppress(FinThesisError, ValueError, OSError):
                name = projects.resolve(paths, project).name
        target = f"{name}/{notebook}" if notebook else f"project {name}"
        return f"{label} · {target} · {state}"

    @api.get("")
    def inventory() -> list[env.EnvironmentSummary]:
        items = env.inventory(paths)
        by_id = {item.id: item for item in items}
        for editor in lab.owned(context):
            status = editor.inspect()
            if status.environment in by_id and status.state in {"starting", "ready", "stopping"}:
                by_id[status.environment].active.append(
                    session_label(
                        editor.label,
                        status.project_id,
                        getattr(editor, "notebook", None),
                        status.state,
                    )
                )
        return items

    @api.get("/progress")
    def current() -> str | None:
        return stage

    @api.get("/packages/search")
    def search_packages(
        q: str = Query(default="", max_length=128),
        offline: bool = False,
        limit: int = Query(default=10, ge=1, le=package_index.MAX_RESULTS),
    ) -> package_index.PackageSearchResponse:
        return package_index.search(q, offline=offline, limit=limit)

    @api.get("/packages/discover")
    def discover_packages() -> list[package_index.PackageCategory]:
        return package_index.discover()

    @api.get("/packages/{name}/metadata")
    def package_metadata(
        name: str,
        python: str = "3.13",
        offline: bool = False,
        include_prereleases: bool = False,
    ) -> package_index.PyPIProject:
        return package_index.metadata(
            name,
            python=python,
            offline=offline,
            include_prereleases=include_prereleases,
        )

    @api.post("/packages/refresh")
    def refresh_package_index() -> package_index.PackageCacheStatus:
        return package_index.refresh()

    @api.post("/create")
    def create(body: EnvironmentCreation) -> env.Environment:
        with operation():
            return env.create(
                paths,
                body.name,
                python=body.python,
                packages=body.packages,
                lock=body.lock,
                offline=body.offline,
                progress=progress,
            )

    @api.post("/assign")
    def assign(body: Assignment) -> None:
        project = projects.resolve(paths, str(body.project))
        env.assign(paths, project, body.environment, body.notebook)

    @api.get("/{identity}")
    def details(identity: str) -> env.EnvironmentDetails:
        return env.details(paths, identity)

    @api.post("/{identity}/updates")
    def updates(identity: UUID) -> list[env.Update]:
        return env.updates(paths, str(identity))

    @api.post("/{identity}/packages/preview")
    def preview_packages(
        identity: UUID, body: PackagePlanRequest
    ) -> package_planning.PackagePreview:
        with operation():
            progress("Resolving dependency changes with uv")
            return package_planning.preview(
                paths,
                str(identity),
                requirements=body.requirements,
                remove=body.remove,
                upgrade=body.upgrade,
                unconstrain=body.unconstrain,
                offline=body.offline,
                progress=progress,
            )

    @api.post("/{identity}/packages/apply")
    def apply_packages(identity: UUID, body: PackagePlanApply) -> package_planning.ApplyResult:
        with operation():
            progress("Preparing the reviewed environment revision")
            return package_planning.apply_preview(
                paths, str(identity), body.plan_id, progress=progress
            )

    @api.post("/{identity}/delete")
    def delete(identity: UUID, body: Deletion) -> None:
        with operation():
            env.delete(paths, str(identity), confirm=body.confirm)

    return api
