"""Authenticated template gallery. Paths are resolved only through checked project identities."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.lab import projects
from forge.lab.editors import Editor
from forge.lab.environments.selection import STANDARD
from forge.lab.projects import gallery, library, templates
from forge.lab.projects import preview as notebooks
from forge.shared.ownership import WorkspaceOwnership
from forge.startup.context import ApplicationContext
from forge.studio import research


class GalleryItem(research.Template):
    editor: Editor
    name: str
    description: str
    tags: str
    preferred_environment: str
    scope: str
    fingerprint: str
    title: str
    category: str
    cells: int
    order: int
    packages: list[str]
    modified: int | None = None


class GalleryChange(gallery.GalleryOptions):
    rename: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")
    delete: bool = False
    metadata: bool = False


class CompatibilityRequest(gallery.GalleryOptions):
    environment: str = Field(default=STANDARD, max_length=36)


def _modified(item: templates.Notebook) -> int | None:
    if item.scope == "builtin":
        return None
    try:
        return int(Path(item.location).stat().st_mtime)
    except OSError:
        return None


def _rendered(item: templates.Notebook) -> bytes:
    """Built-in marimo templates are stored as parts. Show the notebook they generate."""
    if item.location != "builtin/marimo":
        return item.source
    # The generated copy is bound to the destination project at creation.
    return gallery.source(item).replace(b"__finthesis_project__", b"your-project")


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/templates")
    paths = context.paths

    @api.get("")
    def inventory(project: UUID | None = None, editor: Editor | None = None) -> list[GalleryItem]:
        selected = projects.resolve(paths, str(project)) if project else None
        result: list[GalleryItem] = []
        editors: tuple[Editor, ...] = (editor,) if editor else ("marimo", "jupyter")
        for choice in editors:
            for item in templates.inventory(paths, selected, editor=choice):
                if not research.supported_template(item):
                    continue
                identity = item.descriptor.template
                summary = library.summarize(item, choice, _rendered(item))
                result.append(
                    GalleryItem(
                        editor=choice,
                        name=identity.name,
                        tags=identity.tags,
                        description=summary.description,
                        title=summary.title,
                        category=summary.category,
                        cells=summary.cells,
                        order=summary.order,
                        packages=summary.packages,
                        modified=_modified(item),
                        preferred_environment=identity.preferred_environment,
                        reference=item.reference,
                        scope=item.scope,
                        fingerprint=item.fingerprint,
                        parameters=item.descriptor.parameters,
                        dependencies=research.requirements(item.descriptor.dependencies),
                    )
                )
        return result

    def chosen(body: gallery.GalleryOptions) -> templates.Notebook:
        selected = projects.resolve(paths, str(body.project)) if body.project else None
        return gallery.lookup(paths, selected, body)

    @api.post("/notebook")
    def notebook(body: gallery.GalleryOptions) -> notebooks.NotebookPreview:
        item = chosen(body)
        return library.parsed(library.body(item, _rendered(item)), body.editor)

    @api.post("/compatibility")
    def compatibility(body: CompatibilityRequest) -> library.Compatibility:
        item = chosen(body)
        return library.compatibility(paths, item, body.editor, _rendered(item), body.environment)

    @api.get("/drafts")
    def drafts(project: UUID) -> list[gallery.GalleryDraft]:
        return gallery.drafts(projects.resolve(paths, str(project)))

    @api.post("/drafts")
    def start(body: gallery.GalleryOptions) -> gallery.GalleryDraft:
        with WorkspaceOwnership(paths):
            return gallery.start(paths, body)

    @api.post("/preview")
    def preview(body: gallery.GalleryOptions) -> str:
        selected = projects.resolve(paths, str(body.project)) if body.project else None
        return gallery.preview(gallery.lookup(paths, selected, body), body.editor)

    @api.post("/review")
    def review(body: gallery.GallerySubmission) -> gallery.GalleryReview:
        if body.confirm:
            raise HTTPException(422, "Use Publish to confirm reviewed changes.")
        return gallery.publish(paths, body)

    @api.post("/publish")
    def publish(body: gallery.GallerySubmission) -> gallery.GalleryReview:
        if not body.confirm:
            raise HTTPException(422, "Review the template before publishing.")
        with WorkspaceOwnership(paths):
            return gallery.publish(paths, body)

    @api.post("/change")
    def change(body: GalleryChange) -> None:
        if sum((body.delete, bool(body.rename), body.metadata)) != 1 or not body.edit:
            raise HTTPException(422, "Choose a rename, metadata change or confirmed deletion.")
        with WorkspaceOwnership(paths):
            if body.metadata:
                gallery.describe(paths, body)
            else:
                gallery.change(paths, body, rename=body.rename)

    return api
