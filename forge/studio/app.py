"""Serve the installed application and typed local services on a single loopback port."""

import asyncio
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StatusError

from forge.application.controller import Controller
from forge.lab.discovery import Discovery
from forge.lab.news.service import News
from forge.lab.papers.service import Papers
from forge.practice.service import Practice
from forge.shared.database.connection import database_environment, pinned_registry
from forge.shared.database.status import DatabaseInspectionError, inspect_database
from forge.shared.errors import FinThesisError
from forge.shared.presentation.runs import safe_text
from forge.startup.context import ApplicationContext
from forge.studio import (
    adapters,
    add_data,
    alpaca,
    community,
    connect,
    data_sources,
    databento,
    datasets,
    discovery,
    environments,
    get_data,
    history,
    imports,
    instruments,
    lab,
    layout,
    marimo_server,
    my_data,
    my_dataset,
    operations,
    order,
    practice,
    profile_routes,
    programs,
    project_import,
    recovery,
    research,
    study,
    system,
    template_preferences,
    templates,
    tracking,
)
from forge.studio import (
    news as news_routes,
)
from forge.studio import (
    papers as paper_routes,
)
from forge.studio.apps.routes import ICON_POLICY, Apps
from forge.studio.session import Session

ASSETS = Path(__file__).parent / "assets"
API = "/api/v1"


class Context(BaseModel):
    environment: Literal["production", "testing"]
    registry: str | None
    version: str
    browser: bool
    # New in every process, so a tab can tell a restarted Studio from the old one.
    instance: str
    # This process is the result of Studio restarting by itself.
    restarted: bool = False


def problem(status: int, detail: str, field: str | None = None) -> JSONResponse:
    return JSONResponse(
        {"detail": detail, "field": field, "request_id": secrets.token_hex(6)}, status_code=status
    )


def registry(context: ApplicationContext) -> str | None:
    try:
        state = inspect_database(project_root=context.paths.root, testing=context.testing)
    except DatabaseInspectionError:
        # Studio must still start, to say what is wrong and offer what fixes it.
        return None
    return (
        state.database_id
        if state.initialized and not state.pending and not state.missing_schemas
        else None
    )


def create_app(
    context: ApplicationContext,
    session: Session,
    *,
    browser: bool,
    assets: Path = ASSETS,
    switch: Callable[[], Awaitable[str]] | None = None,
    restarter: recovery.Restarter | None = None,
    restarted: bool = False,
) -> FastAPI:
    info = Context(
        environment="testing" if context.testing else "production",
        registry=registry(context),
        version=version("finthesis"),
        browser=browser,
        instance=secrets.token_hex(8),
        restarted=restarted,
    )

    tracker = tracking.TrackingSupervisor(context)
    # Constructing the catalogue opens nothing and never contacts the network.
    catalogue = Discovery(context.paths)
    apps = Apps(context)
    downloads = adapters.Downloads(context)
    brokerage = alpaca.Alpaca(context)
    fetching = get_data.queue(context, brokerage.key)
    project_data = get_data.ProjectData(context, fetching, lambda: downloads.job.state == "running")
    mine = my_dataset.One(context, project_data, downloads)
    orders = order.Orders(context, fetching)
    brokerage.removed = lambda: fetching.stop_source("alpaca")
    connecting = connect.Connect(fetching, brokerage)
    bought = databento.Databento(context, fetching)
    # "For you" follows the specializations chosen in Discover.
    papers = Papers(
        catalogue.store.following,
        repositories=catalogue.texts,
        hidden_repositories=catalogue.hidden_names,
    )

    news = News(context.paths.data_root / "news")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        await asyncio.to_thread(tracking.ensure_storage_dirs, context)
        # Does nothing unless the reader has turned collection on.
        await asyncio.to_thread(news.start)
        if restarter:
            restarter.work.append(work)
        try:
            yield
        finally:
            if restarter:
                restarter.work.remove(work)
            catalogue.synchronizer.stop()
            await asyncio.to_thread(catalogue.login.close)
            await asyncio.to_thread(news.shutdown)
            await asyncio.to_thread(papers.shutdown)
            await asyncio.to_thread(apps.shutdown)
            await asyncio.to_thread(downloads.shutdown)
            await asyncio.to_thread(orders.shutdown)
            await asyncio.to_thread(fetching.shutdown)
            await asyncio.to_thread(mine.works.shutdown)
            try:
                await operations.shutdown(context)
            finally:
                await asyncio.gather(
                    lab.shutdown(context),
                    marimo_server.shutdown(context),
                    asyncio.to_thread(tracker.shutdown),
                )

    app = FastAPI(
        title="FinThesis Studio",
        version=info.version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    def message(detail: str) -> str:
        return (
            safe_text(detail)
            .replace(str(context.paths.data_root), "<data>")
            .replace(str(context.paths.root), "<workspace>")[:500]
        )

    @app.exception_handler(StatusError)
    async def status(_: Request, exc: StatusError) -> JSONResponse:
        response = problem(exc.status_code, message(exc.detail))
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        error = exc.errors()[0]
        field = ".".join(str(part) for part in error["loc"][1:])
        return problem(422, "Check the supplied value and its allowed range.", field)

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        headers = request.headers
        path = request.url.path
        method = request.method
        if headers.getlist("host") != [session.address]:
            return problem(400, "Unexpected Studio host.")
        if path == "/_start":
            if challenge := await session.authorize(request):
                return challenge
            response = session.signed_in(API)
        else:
            if headers.get("origin", session.origin) != session.origin:
                return problem(403, "Use the Studio window for this workspace.")
            if path.startswith("/api"):
                if not session.valid(request.cookies.get(session.cookie, "")):
                    return problem(401, "Run ft studio again for a new sign-in link.")
                if method not in {"GET", "HEAD"}:
                    if (
                        headers.get("origin") != session.origin
                        or headers.get("x-finthesis") != "studio"
                    ):
                        return problem(403, "Return to Studio and submit the review again.")
                    size = headers.get("content-length", "")
                    limit = (
                        # Streamed to disk, never held in memory.
                        add_data.UPLOAD_LIMIT
                        if path == API + "/add/upload"
                        else project_import.UPLOAD_LIMIT
                        if path == API + "/imports/upload"
                        # A person's own history, moved in as one file.
                        else 32 * 1024**2
                        if path == API + "/practice/import"
                        else 8 * 1024**2
                        if path
                        in {
                            API + "/research/replay",
                            API + "/templates/review",
                            API + "/templates/publish",
                        }
                        else 1024**2
                    )
                    if not size.isdecimal() or len(size) > 15 or int(size) > limit:
                        return problem(
                            413, f"Request exceeds the {limit // 1024**2} MiB Studio limit."
                        )
            try:
                with database_environment(testing=context.testing), pinned_registry(info.registry):
                    if (
                        path.startswith(API + "/")
                        and path
                        not in (
                            API + "/context",
                            API + "/diagnostics",
                            API + "/environment",
                            API + "/admin/database",
                            API + "/admin/migrate/preview",
                            API + "/admin/migrate/confirm",
                        )
                        and not path.startswith(API + "/recovery")
                        and not (
                            # These read files of their own and need no registry.
                            path.startswith(
                                tuple(
                                    API + p
                                    for p in (
                                        "/instruments",
                                        "/my-data",
                                        "/get-data/queue",
                                        "/community",
                                    )
                                )
                            )
                        )
                    ):
                        if (
                            not info.registry
                            or await asyncio.to_thread(registry, context) != info.registry
                        ):
                            return problem(
                                409,
                                "Registry unavailable or changed. Check ft database status and restart Studio.",
                            )
                    response = await call_next(request)
            except FinThesisError as exc:
                response = problem(409, message(str(exc)))
            except (OSError, ValueError):
                response = problem(
                    422, "Check the selected object, its permissions and the supplied fields."
                )
            except Exception:
                response = problem(
                    500,
                    "Studio could not complete this request. Inspect the workspace with ft studio doctor.",
                )
        response.headers.update(
            {
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
                "Content-Security-Policy": ICON_POLICY
                if path.startswith(API + "/apps/icon/")
                else "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    @app.get(API + "/context")
    def current() -> Context:
        return info

    @app.get(API + "/editor/{instance}/{key}", include_in_schema=False)
    async def editor(request: Request, instance: str, key: str) -> Response:
        # A link must be followed from the authenticated Studio page, never a
        # different local origin or an embedded frame.
        if (
            request.headers.get("sec-fetch-site") != "same-origin"
            or request.headers.get("sec-fetch-dest") != "document"
        ):
            return problem(403, "Open this notebook from Studio.")
        for server in lab.owned(context):
            if server.status.instance == instance and info.registry:
                return await asyncio.to_thread(server.handoff, instance, key, info.registry)
        return problem(404, "Reopen this notebook from Studio.")

    @app.post(API + "/environment")
    async def open_environment(target: Literal["production", "testing"]) -> str:
        if switch is None or target == info.environment:
            raise FinThesisError("Choose the other environment to open a separate Studio session.")
        return await switch()

    controller = Controller(context)
    refreshes = instruments.Refreshes(context)
    importing = project_import.Jobs()
    adding: dict[str, add_data.Job] = {}

    def jobs() -> list[str]:
        running = (
            (controller.active(), "An operation in Runs"),
            (downloads.job.state == "running", "A data download"),
            (fetching.busy(), "A download in Get data"),
            (bool(mine.works.running()), "Work in My data"),
            (refreshes.job.running, "An instrument refresh"),
            (importing.running(), "A project import"),
            (any(j.status == "running" for j in adding.values()), "A file being added"),
            ((job := apps.jobs.current()) is not None and job.state == "running", "An app install"),
        )
        return [label for busy, label in running if busy]

    work = recovery.Work(context, jobs)
    app.include_router(recovery.router(info, context, restarter, restarted=restarted), prefix=API)
    app.include_router(operations.router(context, controller), prefix=API)
    app.include_router(datasets.router(context), prefix=API)
    app.include_router(data_sources.router(context), prefix=API)
    app.include_router(instruments.router(context, refreshes, brokerage), prefix=API)
    app.include_router(my_data.router(context, project_data, mine), prefix=API)
    app.include_router(adapters.router(downloads), prefix=API)
    app.include_router(order.router(orders), prefix=API)
    app.include_router(get_data.router(context, fetching), prefix=API)
    app.include_router(alpaca.router(brokerage), prefix=API)
    app.include_router(databento.router(bought), prefix=API)
    app.include_router(connect.router(connecting), prefix=API)
    app.include_router(research.router(context), prefix=API)
    app.include_router(project_import.router(context, importing, project_data), prefix=API)
    app.include_router(discovery.router(catalogue), prefix=API)
    app.include_router(news_routes.router(news, context), prefix=API)
    app.include_router(paper_routes.router(papers, context), prefix=API)
    app.include_router(study.router(papers, context), prefix=API)
    app.include_router(practice.router(Practice()), prefix=API)
    app.include_router(community.router(context), prefix=API)
    app.include_router(environments.router(context), prefix=API)
    app.include_router(templates.router(context), prefix=API)
    app.include_router(template_preferences.router(context), prefix=API)
    app.include_router(layout.router(context, info.registry), prefix=API)
    app.include_router(apps.router(), prefix=API)
    app.include_router(programs.router(context), prefix=API)
    app.include_router(lab.router(context), prefix=API)
    app.include_router(marimo_server.router(context), prefix=API)
    app.include_router(system.router(context), prefix=API)
    app.include_router(history.router(context), prefix=API)
    app.include_router(imports.router(context), prefix=API)
    app.include_router(add_data.router(context, adding), prefix=API)
    app.include_router(profile_routes.router(context), prefix=API)
    app.include_router(tracking.router(context, tracker), prefix=API)
    app.mount("/assets", StaticFiles(directory=assets / "assets", check_dir=False), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> Response:
        if path.split("/", 1)[0] == "api":
            return problem(404, "Unknown Studio endpoint.")
        if path in ("mark.svg", "favicon.svg") and (assets / path).is_file():
            return FileResponse(assets / path)
        if "." in path.rsplit("/", 1)[-1] and not path.startswith(
            ("datasets/", "projects/", "runs/", "data-sources/mine/")
        ):
            return problem(404, "Unknown asset.")
        return FileResponse(assets / "index.html")

    return app
