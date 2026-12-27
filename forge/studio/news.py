"""Studio adapter for News. Reads are local; collection is turned on by the reader."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from forge.lab.editors import Editor
from forge.lab.news import dataset, notebook, prices
from forge.lab.news.service import FeedPreview, Imported, News, NewsOverview, NewsPage
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext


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


class NewsKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fred: str | None = Field(default=None, max_length=200)
    binance_key: str | None = Field(default=None, max_length=200)
    binance_secret: str | None = Field(default=None, max_length=200)


class NewsFeedAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2000)
    name: str = Field(default="", max_length=80)


class NewsFeedRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int


class NewsOpml(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1_000_000)


class NewsSaving(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    q: str = Field(default="", max_length=200)
    type: str = Field(default="", max_length=20)
    source: str = Field(default="", max_length=20)
    market: str = Field(default="", max_length=40)
    project: str = Field(default="", max_length=40)


class NewsSaved(BaseModel):
    name: str
    rows: int
    backfilled_rows: int
    start: str
    end: str
    gaps: int
    load: str


class NewsStudy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
    project: UUID
    editor: Editor
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")


class NewsStudied(BaseModel):
    notebook: str


class NewsMarker(BaseModel):
    time: int
    titles: list[str]


class NewsChart(BaseModel):
    market: str
    exchange: str
    interval_seconds: int
    candles: list[prices.Candle]
    markers: list[NewsMarker]


def _saved(manifest: dict[str, Any]) -> NewsSaved:
    name = str(manifest["name"])
    return NewsSaved(
        name=name,
        rows=manifest["rows"],
        backfilled_rows=manifest["backfilled_rows"],
        start=manifest["period"]["start"],
        end=manifest["period"]["end"],
        gaps=len(manifest["gaps"]),
        load=f'from forge.lab.news.dataset import load_news\nevents = load_news("{name}")',
    )


def router(news: News, context: ApplicationContext) -> APIRouter:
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

    def refused(error: FinThesisError) -> HTTPException:
        return HTTPException(422, str(error))

    @api.post("/keys")
    def keys(body: NewsKeys) -> NewsOverview:
        try:
            news.set_keys(body.model_dump(exclude_none=True))
        except FinThesisError as error:
            raise refused(error) from None
        return news.overview()

    @api.post("/feeds/preview")
    def preview(body: NewsFeedAddress) -> FeedPreview:
        try:
            return news.preview_feed(body.url)
        except FinThesisError as error:
            raise refused(error) from None

    @api.post("/feeds/add")
    def add(body: NewsFeedAddress) -> NewsOverview:
        try:
            news.add_feed(body.url, body.name)
        except FinThesisError as error:
            raise refused(error) from None
        return news.overview()

    @api.post("/feeds/remove")
    def remove(body: NewsFeedRemoval) -> NewsOverview:
        news.remove_feed(body.id)
        return news.overview()

    @api.post("/feeds/import")
    def bring(body: NewsOpml) -> Imported:
        try:
            return news.import_feeds(body.text)
        except FinThesisError as error:
            raise refused(error) from None

    @api.get("/feeds/export")
    def export() -> Response:
        return Response(
            news.export_feeds(),
            media_type="text/x-opml",
            headers={"Content-Disposition": 'attachment; filename="finthesis-feeds.opml"'},
        )

    @api.get("/datasets")
    def datasets() -> list[NewsSaved]:
        return [_saved(m) for m in dataset.manifests(dataset.folder(context.paths.data_root))]

    @api.post("/datasets")
    def save(body: NewsSaving) -> NewsSaved:
        filters = {k: v for k, v in body.model_dump(exclude={"name"}).items() if v}
        items = news.page(
            source=body.source,
            kind=body.type,
            text=body.q,
            market=body.market,
            project=body.project,
            limit=1_000_000,
        ).items
        try:
            return _saved(
                dataset.save(
                    dataset.folder(context.paths.data_root),
                    body.name,
                    items,
                    filters=filters,
                    gaps=news.store.gaps() if news.store.path.exists() else [],
                )
            )
        except FinThesisError as error:
            raise refused(error) from None

    @api.post("/datasets/notebook")
    def study(body: NewsStudy) -> NewsStudied:
        try:
            dataset.news_info(body.dataset, data_root=context.paths.data_root)
            with WorkspaceOwnership(context.paths):
                path = notebook.create(
                    context.paths, str(body.project), body.name, body.editor, body.dataset
                )
        except FinThesisError as error:
            raise refused(error) from None
        return NewsStudied(notebook=path.name)

    @api.get("/chart")
    def chart(
        market: Annotated[str, Query(pattern=r"^[A-Z0-9_-]{2,40}$")],
        around: Annotated[str, Query(max_length=25)],
        source: Annotated[str, Query(max_length=20)] = "",
    ) -> NewsChart:
        try:
            moment = prices.seconds(around)
        except ValueError:
            raise HTTPException(422, "Choose an item with a time.") from None
        trades = prices.local_trades(str(context.paths.root), str(context.paths.data_root))
        start, end = moment - 6 * 3600, moment + 24 * 3600
        exchange, interval, candles = prices.series(trades, market, start, end, prefer=source)
        marked: dict[int, list[str]] = {}
        for item in news.page(market=market, limit=1_000_000).items:
            if len(item.published_at) == 10:
                continue
            at = prices.seconds(item.published_at)
            if start <= at < end:
                marked.setdefault(at // interval * interval, []).append(item.title)
        return NewsChart(
            market=market,
            exchange=exchange,
            interval_seconds=interval,
            candles=candles,
            markers=[NewsMarker(time=t, titles=titles) for t, titles in sorted(marked.items())],
        )

    return api
