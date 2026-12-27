"""The Apps page's requests. Changes go through Studio's usual protections."""

import json
import os
import shlex
import threading
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import environments, projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.apps import (
    catalogue,
    containers,
    discovery,
    flathub,
    icons,
    install,
    jobs,
    launch,
)
from forge.studio.apps import suggestions as rules
from forge.studio.session import shared_directory

# A list ID, an installed desktop file ("app.…") or a Flathub app ("flathub:…").
type AppId = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._:-]+$")]
type Action = Literal["open", "install", "add", "start", "retry", "website", "none"]
type ProjectId = UUID | None
ICON_POLICY = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
FILE = "apps.json"


class AppItem(BaseModel):
    id: str
    name: str
    sentence: str
    # None for installed apps that are not on the recommended list.
    goal: catalogue.Goal | None
    label: catalogue.Label | None
    license: str
    website: str
    recommended: bool
    installed: bool
    version: str | None
    opens: catalogue.Opens
    action: Action
    # The package that can be added to an environment, or empty.
    package: str = ""
    # Whether it can also be installed outside any environment.
    computer: bool = False
    container: containers.ContainerStatus | None = None


class AppList(BaseModel):
    desktop: bool
    reason: str
    goals: list[catalogue.GoalName]
    apps: list[AppItem]


class SuggestionItem(BaseModel):
    id: str
    reason: str
    action: Action


class AppReview(BaseModel):
    tool: str
    name: str
    method: install.Method
    command: str
    where: str
    notes: list[str]
    changes: list[str]
    blocked: str
    help: str = ""
    # Whether Studio can run it after the user confirms.
    runs: bool


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: AppId
    project: ProjectId = None
    # Empty for the usual way, "project", or a managed environment's ID.
    environment: str = Field(default="", pattern=r"^$|^project$|^[0-9a-f-]{36}$")


class Hidden(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hidden: list[str] = Field(default_factory=list[str], max_length=200)


class Hide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: AppId


class OpenResult(BaseModel):
    state: Literal["ready", "starting", "unavailable"]
    url: str


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(max_length=20)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delete_data: bool = Field(default=False, strict=True)


class Password(BaseModel):
    password: str


class Log(BaseModel):
    lines: list[str]


class Apps:
    def __init__(self, context: ApplicationContext) -> None:
        self.context = context
        self.cache = discovery.Cache()
        self.jobs = jobs.Jobs()
        self.flathub = flathub.Flathub()
        self._icons: icons.Icons | None = None
        self._writing = threading.Lock()
        # The reviewed plan for each app and project, run only as shown.
        self._reviewed: dict[tuple[str, ProjectId, str], tuple[str, install.Plan]] = {}

    def shutdown(self) -> None:
        self.jobs.shutdown()
        for app in self.hosted.values():
            app.shutdown()

    @cached_property
    def hosted(self) -> dict[str, containers.App]:
        return {
            tool.id: containers.App(tool)
            for tool in catalogue.load().tools
            if tool.install.container
        }

    def container(self, identity: str) -> containers.App:
        app = self.hosted.get(identity)
        if not app:
            raise FinThesisError("Unknown app.")
        return app

    def busy(self, tool: str) -> bool:
        job = self.jobs.current()
        return bool(job and job.tool == tool and job.state == "running")

    def status(self, tool: str) -> containers.ContainerStatus:
        return self.container(tool).status(busy=self.busy(tool))

    def _idle(self, tool: str) -> containers.App:
        if self.busy(tool):
            raise FinThesisError("Wait for the current step to finish, or cancel it.")
        return self.container(tool)

    def open_container(self, tool: str) -> OpenResult:
        app = self.container(tool)
        # A second click joins the start already under way.
        with self._writing:
            if self.busy(tool):
                return OpenResult(state="starting", url="")
            status = app.status()
            if status.state == "running":
                return OpenResult(state="ready", url=status.url)
            if not status.installed:
                return OpenResult(state="unavailable", url="")
            self.jobs.start(
                tool,
                app.tool.name,
                "docker compose up --detach",
                app.start_task(),
                lambda: True,
                doing="Starting…",
                done="Ready.",
            )
        return OpenResult(state="starting", url="")

    def update_container(self, tool: str, version: str) -> jobs.InstallJob:
        app = self.container(tool)
        release = app.release_for(version)
        return self.jobs.start(
            tool,
            app.tool.name,
            f"Update to {release.version} (commit {release.commit[:12]})",
            app.update_task(release),
            lambda: True,
            doing=f"Updating to {release.version}…",
            done=f"Updated to {release.version}.",
        )

    def _container_review(self, tool: catalogue.Tool) -> install.Plan:
        app = self.hosted[tool.id]
        spec = app.spec
        state = app.saved()
        release = containers.Release(
            version=state.version if state else spec.version,
            commit=state.commit if state else spec.commit,
        )
        where = (
            f"{tool.name} {release.version} is built on this computer from "
            f"{spec.source.removeprefix('https://')}."
        )
        try:
            program = containers.docker(spec)
        except containers.Problem as problem:
            return install.Plan("container", "", where, blocked=str(problem), help=problem.help)
        port = app.choose_port()
        command = "\n".join(
            [
                shlex.join(app.build_command(program, release)),
                shlex.join(app.compose(program, "up", "--detach", "--remove-orphans")),
            ]
        )
        notes = (
            f"License: {tool.license}. Commit {release.commit}.",
            "Download size is not known in advance. The first build downloads build tools "
            "and can take a long time.",
            "Runs three services: PostgreSQL, the Tradoor server and its recorder.",
            f"Address: http://localhost:{port}, reachable from this computer only. "
            "The port stays the same from now on.",
            f"Settings and passwords: {app.folder}. Data: Docker volumes of {app.name}.",
            "It keeps running when Studio closes and does not start again after a reboot.",
            *spec.notes,
        )
        return install.Plan(
            "container",
            command,
            where,
            notes=notes,
            task=app.install_task(port),
            check=lambda: True,
        )

    @property
    def icons(self) -> icons.Icons:
        if not self._icons:
            self._icons = icons.Icons(shared_directory(self.context) / "apps-cache")
        return self._icons

    def project(self, identity: ProjectId) -> projects.Project | None:
        return projects.resolve(self.context.paths, str(identity)) if identity else None

    def _python(self, project: projects.Project | None) -> Path | None:
        if not project:
            return None
        try:
            chosen = environments.selected(project)
            return environments.interpreter(self.context.paths, chosen)
        except (FinThesisError, OSError):
            return None

    def _packages(self, project: projects.Project | None) -> dict[str, str]:
        python = self._python(project)
        return discovery.environment_packages(python) if python else {}

    def item(self, found: discovery.Found, packages: dict[str, str], distro: str) -> AppItem:
        tool = found.tool
        if tool.install.container:
            return self.container_item(tool)
        inside = bool(tool.package) and tool.package in packages
        action: Action
        if launch.openable(found):
            action = "open"
        elif found.installed or inside:
            action = "none"
        else:
            how = install.method(tool, distro)
            action = "add" if how == "project" else "website" if how == "website" else "install"
        return AppItem(
            id=tool.id,
            name=tool.name,
            sentence=tool.sentence,
            goal=tool.goal,
            label=tool.label,
            license=tool.license,
            website=tool.website,
            recommended=tool.recommended,
            installed=found.installed or inside,
            version=found.version or (packages.get(tool.package) if inside else None),
            opens=tool.open,
            action=action,
            package=tool.install.project,
            computer=tool.kind != "python"
            and install.method(tool, distro) in ("uv_tool", "flatpak", "distro"),
        )

    def container_item(self, tool: catalogue.Tool) -> AppItem:
        status = self.status(tool.id)
        action: Action = "install"
        if status.state == "running":
            action = "open"
        elif status.state == "failed":
            action = "retry"
        elif status.state == "busy":
            action = "none"
        elif status.installed:
            action = "start"
        return AppItem(
            id=tool.id,
            name=tool.name,
            sentence=tool.sentence,
            goal=tool.goal,
            label=tool.label,
            license=tool.license,
            website=tool.website,
            recommended=tool.recommended,
            installed=status.installed,
            version=status.version if status.installed else None,
            opens=tool.open,
            action=action,
            container=status,
        )

    def listing(self, project: projects.Project | None, *, refresh: bool = False) -> AppList:
        scan = self.cache.get(refresh=refresh)
        packages = self._packages(project)
        distro = install.family()
        python = self._python(project)
        items = [
            self.item(
                discovery.in_environment(found, python) if python else found, packages, distro
            )
            for found in scan.tools.values()
            if found.tool.recommended or found.installed
        ]
        desktop = not launch.desktop_reason()
        items += [
            AppItem(
                id=key,
                name=entry.name,
                sentence="",
                goal=None,
                label=None,
                license="",
                website="",
                recommended=False,
                installed=True,
                version=None,
                opens="desktop",
                action="open" if desktop else "none",
            )
            for key, entry in sorted(scan.others.items(), key=lambda x: x[1].name.casefold())
        ]
        return AppList(
            desktop=desktop,
            reason=launch.desktop_reason(),
            goals=list(catalogue.load().goals),
            apps=items,
        )

    def hidden(self) -> Hidden:
        try:
            path = shared_directory(self.context) / FILE
            if path.is_symlink() or path.stat().st_size > 64 * 1024:
                return Hidden()
            return Hidden.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            return Hidden()

    def hide(self, tool: str) -> None:
        if not catalogue.tool(tool):
            raise FinThesisError("Unknown app.")
        with self._writing:
            value = self.hidden()
            if tool in value.hidden:
                return
            value.hidden.append(tool)
            folder = shared_directory(self.context)
            try:
                with TemporaryDirectory(dir=folder) as pending:
                    path = Path(pending) / FILE
                    path.write_text(json.dumps(value.model_dump()), encoding="utf-8")
                    os.chmod(path, 0o600)
                    path.replace(folder / FILE)
            except OSError:
                raise FinThesisError("Cannot save that choice.") from None

    def suggestions(self, project: projects.Project) -> list[SuggestionItem]:
        signals = rules.scan(self.context.paths, project)
        scan = self.cache.get()
        packages = self._packages(project)
        hidden = set(self.hidden().hidden)
        distro = install.family()
        found: list[SuggestionItem] = []
        for suggestion in rules.rules(signals, gpu=rules.graphics_card()):
            entry = scan.tools.get(suggestion.tool)
            if not entry or suggestion.tool in hidden or not entry.tool.recommended:
                continue
            tool = entry.tool
            # A project package counts only when the project's own Python has it.
            if tool.kind == "python":
                if tool.package in packages or entry.program:
                    continue
            elif entry.installed:
                continue
            how = install.method(tool, distro)
            action: Action = (
                "add" if how == "project" else "website" if how == "website" else "install"
            )
            found.append(SuggestionItem(id=tool.id, reason=suggestion.reason, action=action))
            if len(found) == rules.MAX:
                break
        return found

    def review(self, body: Target) -> AppReview:
        project = self.project(body.project)
        if body.tool.startswith("flathub:"):
            app = self.flathub.app(body.tool.removeprefix("flathub:"))
            name, plan = app.name, install.flatpak(app.id, verified=app.verified)
        elif body.tool in self.hosted:
            name = self.hosted[body.tool].tool.name
            plan = self._container_review(self.hosted[body.tool].tool)
        else:
            tool = catalogue.tool(body.tool)
            if not tool:
                raise FinThesisError("Unknown app.")
            name = tool.name
            plan = install.plan(
                self.context.paths, tool, project, install.family(), body.environment
            )
        key = (body.tool, body.project, body.environment)
        self._reviewed[key] = (name, plan)
        return AppReview(
            tool=body.tool,
            name=name,
            method=plan.method,
            command=plan.command,
            where=plan.where,
            notes=list(plan.notes),
            changes=list(plan.changes),
            blocked=plan.blocked,
            help=plan.help,
            runs=plan.task is not None,
        )

    def _installed(self, tool: str) -> bool:
        """Look again after an install, before Studio offers to open it."""
        scan = self.cache.get(refresh=True)
        if tool.startswith("flathub:"):
            return tool.removeprefix("flathub:") in desktop_ids()
        found = scan.tools[tool]
        return bool(found.program or found.entry)

    def start(self, body: Target) -> jobs.InstallJob:
        key = (body.tool, body.project, body.environment)
        reviewed = self._reviewed.get(key)
        if not reviewed or not reviewed[1].task:
            raise FinThesisError("Review the command before installing.")
        name, plan = reviewed
        task = plan.task
        assert task
        job = self.jobs.start(
            body.tool,
            name,
            plan.command,
            task,
            plan.check or (lambda: self._installed(body.tool)),
        )
        del self._reviewed[key]
        return job

    def router(self) -> APIRouter:
        routes = APIRouter(prefix="/apps")

        @routes.get("")
        def listing(project: ProjectId = None) -> AppList:
            return self.listing(self.project(project))

        @routes.post("/refresh")
        def refresh(project: ProjectId = None) -> AppList:
            return self.listing(self.project(project), refresh=True)

        @routes.get("/icon/{identity}", response_class=Response)
        def icon(identity: AppId) -> Response:
            if identity.startswith("flathub:"):
                app = identity.removeprefix("flathub:")
                url = self.flathub.icons.get(app)
                found = self.icons.flathub(app, url) if url else None
            else:
                found = self.icons.get(self.cache.get(), identity)
            if not found:
                raise HTTPException(404, "No icon.")
            return Response(found[0], media_type=found[1])

        @routes.get("/{tool}/settings")
        def settings(tool: AppId, project: ProjectId = None) -> launch.AppOpenPlan:
            return launch.prepare(self.context, self.cache.get(), tool, project).plan

        @routes.post("/open")
        def open_app(body: Target) -> launch.AppOpenPlan:
            ready = launch.prepare(self.context, self.cache.get(), body.tool, body.project)
            launch.start(ready)
            return ready.plan

        @routes.get("/suggestions/{project}")
        def suggestions(project: UUID) -> list[SuggestionItem]:
            holder = self.project(project)
            assert holder
            return self.suggestions(holder)

        @routes.post("/suggestions/hide")
        def hide(body: Hide) -> None:
            self.hide(body.tool)

        @routes.post("/review")
        def review(body: Target) -> AppReview:
            return self.review(body)

        @routes.post("/install")
        def start(body: Target) -> jobs.InstallJob:
            return self.start(body)

        @routes.get("/job")
        def job() -> jobs.InstallJob | None:
            return self.jobs.current()

        @routes.post("/job/cancel")
        def cancel() -> None:
            self.jobs.cancel()

        @routes.get("/containers/{tool}")
        def container_status(tool: AppId) -> containers.ContainerStatus:
            return self.status(tool)

        @routes.post("/containers/{tool}/open")
        def container_open(tool: AppId) -> OpenResult:
            return self.open_container(tool)

        @routes.post("/containers/{tool}/stop")
        def container_stop(tool: AppId) -> containers.ContainerStatus:
            self._idle(tool).stop()
            return self.status(tool)

        @routes.post("/containers/{tool}/password")
        def container_password(tool: AppId, response: Response) -> Password:
            response.headers["Cache-Control"] = "no-store"
            return Password(password=self.container(tool).password())

        @routes.get("/containers/{tool}/log")
        def container_log(tool: AppId) -> Log:
            return Log(lines=self.container(tool).log())

        @routes.post("/containers/{tool}/settings")
        def container_settings(tool: AppId, body: containers.Settings) -> None:
            self.container(tool).change(stop_with_studio=body.stop_with_studio)

        @routes.post("/containers/{tool}/notice")
        def container_notice(tool: AppId) -> None:
            self.container(tool).change(notice_seen=True)

        @routes.post("/containers/{tool}/check")
        def container_check(tool: AppId, force: bool = False) -> containers.ContainerStatus:
            self.container(tool).check_updates(force=force)
            return self.status(tool)

        @routes.post("/containers/{tool}/update")
        def container_update(tool: AppId, body: Version) -> jobs.InstallJob:
            return self.update_container(tool, body.version)

        @routes.post("/containers/{tool}/remove")
        def container_remove(tool: AppId, body: Removal) -> containers.ContainerStatus:
            self._idle(tool).remove(delete_data=body.delete_data)
            return self.status(tool)

        @routes.get("/flathub")
        def search(q: Annotated[str, Query(max_length=80)]) -> list[flathub.FlathubApp]:
            entries = discovery.desktop_files.scan()
            # A distribution's package has another desktop ID but the same name.
            names = {entry.name.casefold() for entry in entries.values()}
            return [
                item.model_copy(
                    update={"installed": item.id in entries or item.name.casefold() in names}
                )
                for item in self.flathub.search(q)
            ]

        return routes


def desktop_ids() -> set[str]:
    return set(discovery.desktop_files.scan())
