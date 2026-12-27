"""Studio adapter for Papers. Reads are local; refreshes are explicit."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import projects
from forge.lab.editors import Editor
from forge.lab.papers import notebook, service
from forge.lab.papers.library import MAX_NOTE, PaperReading
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext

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


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: str = Field(max_length=20)
    enabled: bool


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2000)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int


class Following(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: service.FollowKind
    value: str = Field(min_length=1, max_length=200)


class Research(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identity
    project: UUID
    editor: Editor
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")


class Researched(BaseModel):
    notebook: str


def router(papers: service.Papers, context: ApplicationContext) -> APIRouter:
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
        follow: Annotated[int, Query(ge=0)] = 0,
    ) -> service.PaperResults:
        return papers.search(tab, q, source, topic, sort, offset, follow)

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

    @api.post("/sources")
    def switch(body: Switch) -> None:
        papers.switch(body.group, body.enabled)

    @api.post("/feeds/preview")
    def preview(body: Address) -> service.FeedPreview:
        return papers.preview_feed(body.url)

    @api.post("/feeds")
    def add(body: Address) -> None:
        papers.add_feed(body.url)

    @api.post("/feeds/remove")
    def remove(body: Removal) -> None:
        papers.remove_feed(body.id)

    @api.get("/repository")
    def repository(id: int) -> list[service.RepositoryPaper]:
        return papers.for_repository(id)

    @api.post("/follows")
    def follow(body: Following) -> None:
        papers.follow(body.kind, body.value)

    @api.post("/follows/seen")
    def seen(body: Removal) -> None:
        papers.seen(body.id)

    @api.post("/follows/remove")
    def unfollow(body: Removal) -> None:
        papers.unfollow(body.id)

    @api.post("/research")
    def research(body: Research) -> Researched:
        paper = papers.paper(body.id)
        try:
            with WorkspaceOwnership(context.paths):
                project = projects.resolve(context.paths, str(body.project))
                path = notebook.create(context.paths, project.id, body.name, body.editor, paper)
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409, "Choose a new notebook name. Existing notebooks cannot be overwritten."
            ) from exc
        return Researched(notebook=path.relative_to(project.directory).as_posix())

    return api
