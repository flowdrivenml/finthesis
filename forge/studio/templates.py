"""Authenticated template gallery. Paths are resolved only through checked project identities."""

from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field

from forge.lab import projects
from forge.lab.editors import Editor
from forge.lab.projects import gallery, templates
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


class GalleryChange(gallery.GalleryOptions):
    rename: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")
    delete: bool = False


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
                result.append(
                    GalleryItem(
                        editor=choice,
                        name=identity.name,
                        tags=identity.tags,
                        description=identity.description,
                        preferred_environment=identity.preferred_environment,
                        reference=item.reference,
                        scope=item.scope,
                        fingerprint=item.fingerprint,
                        parameters=item.descriptor.parameters,
                        dependencies=research.requirements(item.descriptor.dependencies),
                    )
                )
        return result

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
        if body.delete == bool(body.rename) or not body.edit:
            raise HTTPException(422, "Choose either rename or confirmed deletion.")
        with WorkspaceOwnership(paths):
            gallery.change(paths, body, rename=body.rename)

    return api
