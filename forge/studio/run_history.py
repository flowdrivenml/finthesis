"""The runs of the old storage, to read."""

from fastapi import APIRouter
from pydantic import BaseModel

from forge.shared.database import old_registry
from forge.startup.context import ApplicationContext


class OldRun(BaseModel):
    id: str
    action: str
    name: str
    state: str
    started: str


class OldRuns(BaseModel):
    runs: list[OldRun]


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/run-history")

    @api.get("")
    def listed() -> OldRuns:
        found = old_registry.runs(context.paths.root, testing=context.testing)
        return OldRuns(runs=[OldRun(**run._asdict()) for run in found])

    return api
