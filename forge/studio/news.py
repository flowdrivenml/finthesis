"""Studio adapter for News. Reads are local; collection is turned on by the reader."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from forge.lab.news.service import News, NewsOverview, NewsPage
from forge.shared.errors import FinThesisError


class Collect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class SourceSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=20)
    enabled: bool


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=260)


class MarketFollow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str = Field(default="", max_length=40)
    market: str = Field(min_length=1, max_length=40)
    following: bool


def router(news: News) -> APIRouter:
    api = APIRouter(prefix="/news")

    @api.get("")
    def overview() -> NewsOverview:
        return news.overview()

    @api.get("/items")
    def items(
        source: Annotated[str, Query(max_length=20)] = "",
        type: Annotated[str, Query(max_length=20)] = "",
        q: Annotated[str, Query(max_length=200)] = "",
        market: Annotated[str, Query(max_length=40)] = "",
        project: Annotated[str, Query(max_length=40)] = "",
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> NewsPage:
        return news.page(
            source=source, kind=type, text=q, market=market, project=project, limit=limit
        )

    @api.post("/collect")
    def collect(body: Collect) -> NewsOverview:
        news.collect(body.enabled)
        return news.overview()

    @api.post("/refresh")
    def refresh() -> NewsOverview:
        if not news.collecting():
            raise HTTPException(409, "Start collecting first.")
        news.refresh()
        return news.overview()

    @api.post("/source")
    def source(body: SourceSwitch) -> NewsOverview:
        try:
            news.switch(body.source, body.enabled)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from None
        return news.overview()

    @api.post("/contact")
    def contact(body: Contact) -> NewsOverview:
        try:
            news.set_contact(body.email)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from None
        return news.overview()

    @api.post("/follow")
    def follow(body: MarketFollow) -> NewsOverview:
        try:
            news.follow(body.project, body.market, body.following)
        except FinThesisError as error:
            raise HTTPException(422, str(error)) from None
        return news.overview()

    return api
