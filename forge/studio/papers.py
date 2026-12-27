"""Studio adapter for Papers. Reads are local; refreshes are explicit."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.lab.papers import service
from forge.lab.papers.library import MAX_NOTE, PaperReading

Identity = Annotated[str, Field(min_length=3, max_length=2200)]


class PaperChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identity
    reading: PaperReading | Literal["none"] | None = None
    note: str | None = Field(default=None, max_length=MAX_NOTE)
    hidden: bool | None = None


class PaperRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The page was opened, rather than Refresh pressed.
    automatic: bool = False


def router(papers: service.Papers) -> APIRouter:
    api = APIRouter(prefix="/papers")

    @api.get("")
    def overview() -> service.PapersOverview:
        return papers.overview()

    @api.get("/search")
    def search(
        tab: service.Tab = "for_you",
        q: Annotated[str, Query(max_length=200)] = "",
        source: service.SourceGroup = "",
        topic: Annotated[str, Query(max_length=80)] = "",
        sort: service.Sort = "best",
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> service.PaperResults:
        return papers.search(tab, q, source, topic, sort, offset)

    @api.get("/item")
    def item(identity: Annotated[str, Query(alias="id", max_length=2200)]) -> service.PaperDetail:
        return papers.detail(identity)

    @api.post("/item")
    def change(body: PaperChange) -> None:
        papers.change(body.id, body.reading, body.note, body.hidden)

    @api.post("/refresh")
    def refresh(body: PaperRefreshRequest) -> service.PaperRefresh:
        return papers.refresh(automatic=body.automatic)

    @api.post("/refresh/cancel")
    def cancel() -> None:
        papers.cancel()

    return api
