"""Studio adapter for the Discover catalogue. Reads are local; refreshes are explicit."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from forge.lab.discovery import definitions, osv, service
from forge.lab.discovery.definitions import Category
from forge.lab.discovery.login import LoginStatus
from forge.lab.discovery.models import Decision, Filters, Reason
from forge.lab.discovery.sync import Mode, SyncStatus

Name = Annotated[str, Field(min_length=1, max_length=80, pattern=r"\S")]
CategoryId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]


class RequestData(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Refresh(RequestData):
    mode: Mode = "full"
    categories: list[CategoryId] = Field(default_factory=list[str], max_length=64)
    # The reader shows general tools, so their unpaired searches are wanted too.
    tools: bool = False


class GitHubSearch(RequestData):
    query: str = Field(min_length=1, max_length=200)
    language: str = Field(default="", max_length=40)
    min_stars: int = Field(default=0, ge=0, le=10_000_000)


class Lookup(RequestData):
    full_name: str = Field(min_length=3, max_length=141)


class Bookmark(RequestData):
    saved: bool


class CollectionCreation(RequestData):
    name: Name
    kind: Literal["static", "smart"]
    filters: Filters | None = None


class CollectionChange(RequestData):
    name: Name | None = None
    filters: Filters | None = None
    pinned: bool | None = None


class Duplication(RequestData):
    name: Name


class Membership(RequestData):
    repository: int
    member: bool


class Stars(RequestData):
    username: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")


class Enablement(RequestData):
    enabled: bool


class Following(RequestData):
    following: bool


class Safety(RequestData):
    packages: list[osv.Wanted] = Field(min_length=1, max_length=40)


class Trust(RequestData):
    trusted: bool


class Judgement(RequestData):
    decision: Decision | None
    reason: Reason | None = None


class Import(RequestData):
    text: str = Field(max_length=definitions.MAX_DOCUMENT)
    replace: bool = False


class Exported(BaseModel):
    text: str


class Created(BaseModel):
    id: str


class Added(BaseModel):
    id: int


def router(discovery: service.Discovery) -> APIRouter:
    api = APIRouter(prefix="/discover")

    @api.get("")
    def overview(environment: str = Query(default="standard", max_length=36)) -> service.Overview:
        return discovery.overview(environment)

    @api.post("/search")
    def search(body: service.SearchRequest) -> service.SearchResponse:
        return discovery.search(body)

    @api.get("/repositories/{identity}")
    def repository(
        identity: int, environment: str = Query(default="standard", max_length=36)
    ) -> service.RepositoryDetail:
        return discovery.detail(identity, environment)

    @api.post("/repositories/{identity}/readme")
    def readme(identity: int) -> service.Readme:
        return discovery.readme(identity)

    @api.post("/repositories/{identity}/releases")
    def releases(identity: int) -> list[service.Release]:
        return discovery.releases(identity)

    @api.post("/repositories/{identity}/packages")
    def check_packages(identity: int) -> None:
        discovery.check_packages(identity)

    @api.post("/repositories/{identity}/bookmark")
    def bookmark(identity: int, body: Bookmark) -> None:
        discovery.store.set_bookmark(identity, body.saved)

    @api.get("/avatars/{owner}", include_in_schema=False)
    def avatar(owner: int) -> Response:
        image = discovery.avatar(owner)
        if not image:
            raise HTTPException(404, "No cached image.")
        return Response(image[1], media_type=image[0])

    @api.get("/sync")
    def status() -> SyncStatus:
        return discovery.synchronizer.status()

    @api.post("/sync")
    def refresh(body: Refresh) -> SyncStatus:
        return discovery.refresh(body.mode, body.categories, tools=body.tools)

    @api.post("/sync/cancel")
    def cancel() -> SyncStatus:
        discovery.synchronizer.stop()
        return discovery.synchronizer.status()

    @api.post("/github/search")
    def github_search(body: GitHubSearch) -> service.GitHubResults:
        return discovery.search_github(body.query, language=body.language, min_stars=body.min_stars)

    @api.post("/github/repository")
    def github_repository(body: Lookup) -> Added:
        return Added(id=discovery.add_repository(body.full_name))

    @api.get("/login")
    def login_status() -> LoginStatus:
        return discovery.login_status()

    @api.post("/login/start")
    def login_start() -> LoginStatus:
        discovery.login.start()
        return discovery.login_status()

    @api.post("/login/cancel")
    def login_cancel() -> LoginStatus:
        discovery.login.cancel()
        return discovery.login_status()

    @api.post("/login/disconnect")
    def login_disconnect() -> LoginStatus:
        discovery.login.disconnect()
        return discovery.login_status()

    @api.get("/login/avatar", include_in_schema=False)
    def login_avatar(fetch: bool = False) -> Response:
        image = discovery.login_avatar(fetch=fetch)
        if not image:
            raise HTTPException(404, "No picture.")
        return Response(image[1], media_type=image[0])

    @api.post("/stars")
    def import_stars(body: Stars) -> service.StarAccount:
        return discovery.import_stars(body.username)

    @api.post("/stars/remove")
    def remove_stars(body: Stars) -> None:
        discovery.store.remove_stars(body.username)

    @api.post("/collections")
    def create_collection(body: CollectionCreation) -> Created:
        return Created(id=discovery.create_collection(body.name, body.kind, body.filters))

    @api.post("/collections/{identity}")
    def change_collection(identity: str, body: CollectionChange) -> None:
        discovery.store.update_collection(
            identity,
            name=body.name,
            filters=body.filters.model_dump_json() if body.filters else None,
            pinned=body.pinned,
        )

    @api.post("/collections/{identity}/duplicate")
    def duplicate_collection(identity: str, body: Duplication) -> Created:
        return Created(id=discovery.store.duplicate_collection(identity, body.name))

    @api.post("/collections/{identity}/delete")
    def delete_collection(identity: str) -> None:
        discovery.store.delete_collection(identity)

    @api.post("/collections/{identity}/members")
    def member(identity: str, body: Membership) -> None:
        discovery.store.set_member(identity, body.repository, body.member)

    @api.post("/rules")
    def save_rule(body: Category) -> None:
        discovery.definitions.save(body)

    @api.post("/rules/preview")
    def preview_rule(body: Category) -> service.RulePreview:
        return discovery.preview(body)

    @api.post("/rules/{identity}/enabled")
    def enable_rule(identity: str, body: Enablement) -> None:
        discovery.definitions.set_enabled(identity, body.enabled)

    @api.post("/rules/{identity}/delete")
    def delete_rule(identity: str) -> None:
        discovery.definitions.remove(identity)

    @api.post("/rules/restore")
    def restore_rules() -> None:
        discovery.definitions.restore_defaults()

    @api.get("/rules/export")
    def export_rules() -> Exported:
        return Exported(text=discovery.definitions.export())

    @api.post("/rules/import")
    def import_rules(body: Import) -> list[str]:
        return discovery.definitions.import_rules(body.text, replace=body.replace)

    @api.post("/specializations/{identity}/following")
    def follow(identity: CategoryId, body: Following) -> None:
        discovery.follow(identity, body.following)

    @api.get("/hidden")
    def hidden() -> list[service.Hidden]:
        return discovery.hidden()

    @api.post("/repositories/{identity}/decision")
    def decide(identity: int, body: Judgement) -> None:
        discovery.decide(identity, body.decision, body.reason)

    @api.post("/repositories/{identity}/trust")
    def trust(identity: int, body: Trust) -> None:
        discovery.trust(identity, body.trusted)

    @api.post("/packages/safety")
    def safety_check(body: Safety) -> list[osv.Checked]:
        return discovery.check_malicious(body.packages)

    @api.post("/cache/clear")
    def clear_cache() -> None:
        if discovery.synchronizer.status().state == "running":
            raise HTTPException(409, "Cancel the running refresh before clearing the cache.")
        discovery.store.clear_cache()

    return api
