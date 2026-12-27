"""Research project inventory and exclusive reviewed notebook creation."""

import hashlib
from contextlib import suppress
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from forge.historical.archives.storage.files import disk
from forge.lab import (
    covers,
    editors,
    environments,
    handoff,
    notebooks,
    projects,
    scratchpad,
    starters,
)
from forge.lab.editors import Editor
from forge.lab.environments.selection import associations
from forge.lab.projects import bundles, imported, templates
from forge.shared import templates as contracts
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.redaction import sensitive_field
from forge.startup.context import ApplicationContext
from forge.studio import layout
from forge.studio.datasets import Clock, Selection, selected

type Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")]


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


class ProjectCreation(NewProject):
    description: str = Field(default="", max_length=500)
    environment: str = Field(default="standard", max_length=36)
    starter: str = Field(default="", max_length=64)


class ImportTemplate(NewProject):
    scope: Literal["workspace", "project", "bundle"]
    files: list[Annotated[str, Field(min_length=1, max_length=256)]] = Field(
        min_length=1, max_length=64
    )


class ProjectDraft(NewProject):
    reference: str = Field(min_length=1, max_length=256)
    parameters: dict[str, contracts.Scalar] = Field(
        default_factory=dict[str, contracts.Scalar], max_length=64
    )
    confirm: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class ProjectPreview(BaseModel):
    digest: str
    fingerprint: str
    files: tuple[str, ...]
    project_id: str | None


class Starter(BaseModel):
    key: str
    title: str
    description: str
    notebooks: list[str]


class Project(BaseModel):
    id: str
    name: str
    notebooks: list[str]
    description: str
    environment: str
    overrides: dict[str, str]
    modified: dict[str, int]
    kind: Literal["research", "scratchpad"]
    # Where an imported project came from; empty for your own.
    source: str
    # Notebooks among an imported project's own files.
    imported_notebooks: list[str] = []
    # These two come first: the field below hides the module's name from them.
    cover: covers.CoverLook | None
    cover_style: covers.CoverStyle | None
    covers: dict[str, covers.Topic | covers.CoverLook]


class CoverChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebook: str = Field(min_length=1, max_length=256)
    topic: covers.Topic | None = None
    look: covers.CoverLook | None = None


class ProjectCover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    look: covers.CoverLook | None = None


class ProjectCoverStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: covers.CoverStyle | None = None


class ScratchNotebook(NewProject):
    editor: Editor = "marimo"
    python_environment: str = Field(default="", max_length=36)


class ScratchCreated(BaseModel):
    project: str
    notebook: str


class NotebookChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: str = Field(min_length=1, max_length=256)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: notebooks.Action
    name: Name | None = None
    target: UUID | None = None
    confirm: str = Field(default="", max_length=256)


class Template(BaseModel):
    reference: str
    parameters: dict[str, contracts.Parameter]
    dependencies: list[str]


class Notebook(NewProject):
    python_environment: str = Field(default="", max_length=36)
    editor: Editor = "marimo"
    template: str | None = Field(default=None, min_length=1, max_length=256)
    parameters: dict[str, contracts.Scalar] = Field(
        default_factory=dict[str, contracts.Scalar], max_length=64
    )


class Proposal(Selection, Notebook):
    project: UUID
    additional_streams: list[Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]] = Field(
        default_factory=list[str], max_length=7
    )


class Confirmation(Proposal):
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class Review(BaseModel):
    editor: Editor
    digest: str
    project: str
    notebook: str
    destination: str
    template: str
    parameters: dict[str, contracts.Scalar]
    inputs: list[str]
    dependencies: list[str]
    python_environment: str
    kernel: str
    environment: str
    registry: str
    start: str | None
    end: str | None
    time_field: Clock


def _project(item: projects.Project) -> Project:
    assignments = associations(item)
    files = editors.notebooks(item)
    meta = projects.configuration(item)["project"]
    saved = covers.load(item)
    return Project(
        description=str(meta.get("description", ""))[:500],
        environment=assignments.environment,
        overrides=assignments.notebooks,
        modified={
            name: int((item.directory / "notebooks" / name).lstat().st_mtime) for name in files
        },
        id=item.id,
        name=item.name,
        notebooks=["notebooks/" + name for name in files],
        kind="scratchpad" if meta.get("kind") == scratchpad.KIND else "research",
        source=imported.source_label(item),
        imported_notebooks=imported.notebooks(item),
        covers={k: v for k, v in saved.notebooks.items() if k in files},
        cover=saved.project,
        cover_style=saved.style,
    )


def requirements(value: contracts.Dependencies) -> list[str]:
    return [
        f"{label} · {item}"
        for label, items in (
            ("Python", value.python),
            ("Rust", value.rust),
            ("Capability", value.capabilities),
            ("Project", value.project_types),
        )
        for item in items
    ]


def supported_template(item: contracts.Template) -> bool:
    for key, spec in item.descriptor.parameters.items():
        if sensitive_field(key) or any(
            type(n) is int and abs(n) >= 2**53
            for n in (spec.default, spec.minimum, spec.maximum, *spec.allowed)
        ):
            return False
    return True


def _catalogue(
    context: ApplicationContext, project: projects.Project, editor: Editor
) -> list[Template]:
    return [
        Template(
            reference=t.reference,
            parameters=t.descriptor.parameters,
            dependencies=requirements(t.descriptor.dependencies),
        )
        for t in templates.inventory(context.paths, project, editor=editor)
        if supported_template(t)
    ]


def _parameters(available: list[templates.Notebook], request: Notebook) -> dict[str, object]:
    if not request.template and not request.parameters:
        return {}
    template = contracts.resolve(available, request.template or "exploration")
    if not supported_template(template):
        raise HTTPException(
            422, "Credential or unsafe integer parameters are unavailable in Studio."
        )
    params: dict[str, object] = dict(request.parameters)
    for key, value in request.parameters.items():
        if type(value) is int:
            if abs(value) >= 2**53:
                raise HTTPException(422, "Integer parameter exceeds the browser's safe range.")
            spec = template.descriptor.parameters.get(key)
            if spec and spec.type == "float":
                params[key] = float(value)
    return params


async def _review(ctx: ApplicationContext, request: Proposal) -> Review:
    groups = await selected(ctx, request, *request.additional_streams)
    project_id = str(request.project)
    project = await disk(projects.resolve, ctx.paths, project_id)
    if project.id != project_id:
        raise HTTPException(409, "The project identity changed. Choose a project again.")
    available = await disk(templates.inventory, ctx.paths, project, editor=request.editor)
    params = _parameters(available, request)
    args = (ctx.paths, project_id, request.name, request.template or "exploration", params)
    environment = request.python_environment or environments.selected(project)
    environments.interpreter(ctx.paths, environment)
    checked = await handoff.validate(ctx.paths, groups)
    plan = await disk(handoff.render_preview, *args, checked, editor=request.editor)
    digest = hashlib.sha256(
        f"{plan.preview}:{environment}:{request.python_environment}".encode()
    ).hexdigest()
    if isinstance(request, Confirmation):
        if request.digest != digest:
            raise ValueError("The reviewed notebook or environment changed.")
        with environments.lease(ctx.paths, environment):
            plan = await disk(handoff.publish, *args, checked, plan.preview, editor=request.editor)
            if request.python_environment:
                environments.assign(ctx.paths, project, environment, plan.notebook.name)
    member = groups[0].members[0]
    return Review(
        digest=digest,
        python_environment=environments.name(ctx.paths, environment),
        project=project.id,
        notebook=plan.notebook.relative_to(project.directory).as_posix(),
        destination=plan.notebook.relative_to(ctx.paths.root).as_posix(),
        template=plan.reference,
        parameters=plan.parameters,
        inputs=[group.label for group in groups],
        dependencies=requirements(contracts.Dependencies.model_validate(plan.dependencies)),
        editor=request.editor,
        kernel="FinThesis Research" if request.editor == "jupyter" else "marimo",
        environment=member.source.environment,
        registry=str(member.source.registry),
        start=request.start,
        end=request.end,
        time_field=request.time_field,
    )


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()

    @api.get("/projects")
    def index() -> list[Project]:
        return [
            _project(project) for project in projects.discover(context.paths, limit=512).projects
        ]

    @api.post("/projects")
    def create(body: ProjectCreation) -> Project:
        if body.starter and body.starter not in starters.STARTERS:
            raise HTTPException(422, "Choose an available project template.")
        try:
            with WorkspaceOwnership(context.paths):
                with environments.lease(context.paths, body.environment):
                    project = projects.initialize(
                        context.paths, body.name, description=body.description
                    )
                    if body.environment != environments.STANDARD:
                        environments.assign(context.paths, project, body.environment)
                    if body.starter:
                        starters.fill(context.paths, project, body.starter)
                    return _project(project)
        except (FinThesisError, OSError) as exc:
            raise HTTPException(
                409,
                "Cannot create project. Use a unique name and wait for active writes to finish.",
            ) from exc

    @api.get("/projects/{project_id}/templates")
    def catalogue(project_id: UUID, editor: Editor = "marimo") -> list[Template]:
        return _catalogue(context, projects.resolve(context.paths, str(project_id)), editor)

    @api.post("/projects/{project_id}/notebooks")
    def create_notebook(project_id: UUID, body: Notebook) -> dict[str, str]:
        try:
            with WorkspaceOwnership(context.paths):
                project = projects.resolve(context.paths, str(project_id))
                available = templates.inventory(context.paths, project, editor=body.editor)
                environment = body.python_environment or environments.selected(project)
                with environments.lease(context.paths, environment):
                    path = editors.notebook(
                        context.paths,
                        project.id,
                        body.name,
                        body.editor,
                        body.template,
                        parameters=_parameters(available, body),
                    )
                    if body.python_environment:
                        environments.assign(context.paths, project, environment, path.name)
                return {
                    "notebook": path.relative_to(project.directory).as_posix(),
                    "editor": body.editor,
                }
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409,
                "Check the project, notebook name and template. Existing notebooks cannot be overwritten.",
            ) from exc

    @api.post("/projects/{project_id}/cover")
    def cover(project_id: UUID, body: CoverChoice) -> None:
        with WorkspaceOwnership(context.paths):
            project = projects.resolve(context.paths, str(project_id))
            covers.assign(project, body.notebook, body.look or body.topic)

    @api.post("/projects/{project_id}/cover/project")
    def project_cover(project_id: UUID, body: ProjectCover) -> None:
        with WorkspaceOwnership(context.paths):
            covers.assign_project(projects.resolve(context.paths, str(project_id)), body.look)

    @api.post("/projects/{project_id}/cover/picture")
    async def cover_picture(project_id: UUID, request: Request) -> str:
        """Store a resized picture. It is shown once a cover chooses it."""
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > covers.PICTURE_LIMIT:
                raise HTTPException(413, "That picture is still too large after resizing.")
        with WorkspaceOwnership(context.paths):
            project = projects.resolve(context.paths, str(project_id))
            return covers.save_picture(project, bytes(data))

    @api.get("/projects/{project_id}/cover/picture/{name}")
    def show_picture(project_id: UUID, name: str) -> FileResponse:
        project = projects.resolve(context.paths, str(project_id))
        return FileResponse(
            covers.picture_path(project, name),
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @api.post("/projects/{project_id}/cover/style")
    def cover_style(project_id: UUID, body: ProjectCoverStyle) -> None:
        with WorkspaceOwnership(context.paths):
            covers.assign_style(projects.resolve(context.paths, str(project_id)), body.style)

    @api.post("/scratchpad/notebooks")
    def scratch_notebook(body: ScratchNotebook) -> ScratchCreated:
        try:
            with WorkspaceOwnership(context.paths):
                project, path = scratchpad.create(
                    context.paths, body.name, body.editor, body.python_environment
                )
                return ScratchCreated(
                    project=project.id,
                    notebook=path.relative_to(project.directory).as_posix(),
                )
        except (FinThesisError, OSError) as exc:
            raise HTTPException(
                409,
                "Check the notebook name. Existing notebooks cannot be overwritten.",
            ) from exc

    @api.get("/projects/{project_id}/notebook")
    def inspect(project_id: UUID, file: str) -> notebooks.Inspection:
        project = projects.resolve(context.paths, str(project_id))
        return notebooks.inspect(project, file)

    @api.post("/projects/{project_id}/notebook")
    def edit(project_id: UUID, body: NotebookChange) -> str | None:
        with WorkspaceOwnership(context.paths):
            project = projects.resolve(context.paths, str(project_id))
            target = projects.resolve(context.paths, str(body.target)) if body.target else None
            output = notebooks.change(
                context.paths,
                project,
                body.file,
                body.version,
                body.action,
                name=body.name or "",
                target=target,
                confirm=body.confirm,
            )
        if body.action != "duplicate":
            # The notebook change has happened. A pin that cannot follow only shows as missing.
            with suppress(FinThesisError):
                destination = target.id if body.action == "move" and target else project.id
                layout.follow(context, project.id, body.file, destination, output)
        return output

    @api.post("/projects/{project_id}/templates")
    def save_template(project_id: UUID, body: ImportTemplate) -> dict[str, str]:
        try:
            with WorkspaceOwnership(context.paths):
                source = projects.resolve(context.paths, str(project_id))
                if body.scope == "bundle":
                    bundles.create(context.paths, body.name, source.directory, body.files)
                else:
                    if len(body.files) != 1 or body.files[0] not in _project(source).notebooks:
                        raise HTTPException(422, "Select a project notebook.")
                    templates.create(
                        context.paths,
                        source if body.scope == "project" else None,
                        body.name,
                        source.directory / body.files[0],
                    )
                return {"name": body.name}
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409,
                "Choose standalone files without project-bound data cells and a new template name.",
            ) from exc

    @api.get("/research/starters")
    def project_starters() -> list[Starter]:
        return [
            Starter(
                key=key,
                title=item.title,
                description=item.description,
                notebooks=[name + ".py" for name, _ in item.notebooks],
            )
            for key, item in starters.STARTERS.items()
        ]

    @api.get("/research/bundles")
    def project_templates() -> list[Template]:
        return [
            Template(
                reference=item.reference,
                parameters=item.descriptor.parameters,
                dependencies=requirements(item.descriptor.dependencies),
            )
            for item in bundles.inventory(context.paths)
            if supported_template(item)
        ]

    @api.post("/research/bundles")
    def generate_project(body: ProjectDraft) -> ProjectPreview:
        try:
            with WorkspaceOwnership(context.paths):
                item = contracts.resolve(bundles.inventory(context.paths), body.reference)
                if not supported_template(item) or any(
                    type(n) is int and abs(n) >= 2**53 for n in body.parameters.values()
                ):
                    raise HTTPException(422, "Use browser-safe template parameters.")
                result = bundles.generate(
                    context.paths, body.name, item.reference, dict(body.parameters), body.confirm
                )
                return ProjectPreview(
                    digest=result.preview,
                    fingerprint=result.fingerprint,
                    files=result.files,
                    project_id=result.project.id if result.project else None,
                )
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409,
                "Check the project name and parameters. Review the current template before creating the project.",
            ) from exc

    @api.post("/research/selections/preview")
    async def preview(request: Proposal) -> Review:
        try:
            return await _review(context, request)
        except (FinThesisError, OSError, ValueError) as exc:
            raise HTTPException(
                422,
                "Check project, stream, template parameters and notebook name. Existing notebooks cannot be overwritten.",
            ) from exc

    @api.post("/research/selections/confirm")
    async def confirm(request: Confirmation) -> Review:
        try:
            with WorkspaceOwnership(context.paths):
                return await _review(context, request)
        except (FinThesisError, OSError, ValueError) as exc:
            raise HTTPException(
                409,
                "Review expired, workspace busy or notebook already exists. Refresh the project before reviewing again.",
            ) from exc

    return api
