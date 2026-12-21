"""Research project inventory and exclusive reviewed notebook creation."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from forge.historical.archives.storage.files import disk
from forge.lab import editors, handoff, projects
from forge.lab.editors import Editor
from forge.lab.projects import bundles, templates
from forge.shared import templates as contracts
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership
from forge.shared.presentation.redaction import sensitive_field
from forge.startup.context import ApplicationContext
from forge.studio.datasets import Clock, Selection, selected

type Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")]


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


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


class Project(BaseModel):
    id: str
    name: str
    notebooks: list[str]


class Template(BaseModel):
    reference: str
    parameters: dict[str, contracts.Parameter]
    dependencies: list[str]


class Notebook(NewProject):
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
    kernel: str
    environment: str
    registry: str
    start: str | None
    end: str | None
    time_field: Clock


def _project(item: projects.Project) -> Project:
    return Project(
        id=item.id,
        name=item.name,
        notebooks=["notebooks/" + name for name in editors.notebooks(item)],
    )


def _requirements(value: contracts.Dependencies) -> list[str]:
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


def _supported(item: contracts.Template) -> bool:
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
            dependencies=_requirements(t.descriptor.dependencies),
        )
        for t in templates.inventory(context.paths, project, editor=editor)
        if _supported(t)
    ]


def _parameters(available: list[templates.Notebook], request: Notebook) -> dict[str, object]:
    if not request.template and not request.parameters:
        return {}
    template = contracts.resolve(available, request.template or "exploration")
    if not _supported(template):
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
    if isinstance(request, Confirmation):
        checked = await handoff.validate(ctx.paths, groups)
        plan = await disk(handoff.publish, *args, checked, request.digest, editor=request.editor)
    else:
        plan = await handoff.preview(*args, groups, editor=request.editor)
    member = groups[0].members[0]
    return Review(
        digest=plan.preview,
        project=project.id,
        notebook=plan.notebook.relative_to(project.directory).as_posix(),
        destination=plan.notebook.relative_to(ctx.paths.root).as_posix(),
        template=plan.reference,
        parameters=plan.parameters,
        inputs=[group.label for group in groups],
        dependencies=_requirements(contracts.Dependencies.model_validate(plan.dependencies)),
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
    def create(body: NewProject) -> Project:
        try:
            with WorkspaceOwnership(context.paths):
                return _project(projects.initialize(context.paths, body.name))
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
                path = editors.notebook(
                    context.paths,
                    project.id,
                    body.name,
                    body.editor,
                    body.template,
                    parameters=_parameters(available, body),
                )
                return {
                    "notebook": path.relative_to(project.directory).as_posix(),
                    "editor": body.editor,
                }
        except (FinThesisError, ValueError, OSError) as exc:
            raise HTTPException(
                409,
                "Check the project, notebook name and template. Existing notebooks cannot be overwritten.",
            ) from exc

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

    @api.get("/research/bundles")
    def project_templates() -> list[Template]:
        return [
            Template(
                reference=item.reference,
                parameters=item.descriptor.parameters,
                dependencies=_requirements(item.descriptor.dependencies),
            )
            for item in bundles.inventory(context.paths)
            if _supported(item)
        ]

    @api.post("/research/bundles")
    def generate_project(body: ProjectDraft) -> ProjectPreview:
        try:
            with WorkspaceOwnership(context.paths):
                item = contracts.resolve(bundles.inventory(context.paths), body.reference)
                if not _supported(item) or any(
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
