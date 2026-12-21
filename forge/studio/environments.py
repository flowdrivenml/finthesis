"""Studio adapter for the same locked uv operations as ft env."""

import threading
from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import environments as env
from forge.lab import projects
from forge.lab.environments.management import Action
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

    @api.get("")
    def inventory() -> list[env.EnvironmentSummary]:
        items = env.inventory(paths)
        by_id = {item.id: item for item in items}
        for editor in lab.owned(context):
            status = editor.inspect()
            if status.environment in by_id and status.state in {"starting", "ready", "stopping"}:
                by_id[status.environment].active.append(
                    f"{editor.label} · {getattr(editor, 'notebook', None) or status.project_id}"
                )
        return items

    @api.get("/progress")
    def current() -> str | None:
        return stage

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

    @api.post("/{identity}/delete")
    def delete(identity: UUID, body: Deletion) -> None:
        with operation():
            env.delete(paths, str(identity), confirm=body.confirm)

    @api.post("/{identity}/packages/{action}")
    def packages(identity: UUID, action: Action, body: PackageChange) -> env.Environment:
        with operation():
            return env.change(
                paths, str(identity), action, body.packages, offline=body.offline, progress=progress
            )

    return api
