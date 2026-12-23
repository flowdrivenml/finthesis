"""Independent notebook copies, staged template drafts and reviewed publication."""

import ast
import hashlib
import json
import os
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import tomlkit
from pydantic import BaseModel, ConfigDict, Field

from forge.lab import editors, environments, projects, reactive
from forge.lab.editors import Editor
from forge.lab.projects import portable, templates
from forge.shared import templates as contracts
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.presentation.redaction import sensitive_field

type Scope = Literal["workspace", "project"]


class GalleryOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}$")
    editor: Editor
    project: UUID | None = None
    description: str = Field(default="", max_length=256)
    tags: str = Field(default="", max_length=128)
    preferred_environment: str = Field(default="", max_length=96)
    scope: Scope = "workspace"
    reference: str = Field(default="", max_length=256)
    fingerprint: str = Field(default="", max_length=64)
    edit: bool = False
    category: str = Field(default="", pattern=r"^[a-z-]{0,32}$")


class GallerySubmission(GalleryOptions):
    notebook: str = Field(default="", max_length=256)
    upload: str = ""
    rebind: bool = False
    parameterize: list[str] = Field(default_factory=list[str], max_length=64)
    confirm: str = ""


class GalleryDraft(GalleryOptions):
    notebook: str


class GalleryReview(BaseModel):
    digest: str
    source: str
    dependencies: list[str]
    parameters: list[str]
    binding: str
    candidates: list[str]


def _project(paths: ProjectPaths, options: GalleryOptions) -> projects.Project | None:
    if options.project is not None:
        return projects.resolve(paths, str(options.project))
    if options.scope == "project":
        raise FinThesisError("Choose a project for a project-specific template.")
    return None


def lookup(
    paths: ProjectPaths, project: projects.Project | None, options: GalleryOptions
) -> templates.Notebook:
    item = contracts.resolve(
        templates.inventory(paths, project, editor=options.editor), options.reference
    )
    if item.fingerprint != options.fingerprint:
        raise FinThesisError("Template changed. Refresh and review it again.")
    if options.edit and (
        item.scope != options.scope or item.descriptor.template.name != options.name
    ):
        raise FinThesisError("Edits require the original personal template name and scope.")
    return item


def source(item: templates.Notebook) -> bytes:
    if item.location == "builtin/marimo":
        return reactive.render(
            item.source,
            "__finthesis_project__",
            item.reference,
            item.fingerprint,
            item.descriptor.resolve({}),
            None,
        ).encode()
    return item.source


def _jupyter(raw: bytes, rebind: bool) -> tuple[str, list[str]]:
    if rebind:
        doc = json.loads(raw, object_pairs_hook=templates.unique)
        if not isinstance(doc, dict) or not isinstance(
            cast(dict[str, Any], doc).get("cells"), list
        ):
            raise FinThesisError("Invalid notebook.")
        data = cast(dict[str, Any], doc)
        for cell in list(data["cells"]):
            if cell.get("id") != "forge-data":
                continue
            text = "".join(cell["source"])
            body = ast.parse(text).body
            if len(body) not in (2, 3) or not isinstance(body[-1], ast.Assign):
                raise FinThesisError("Separate custom code from the reviewed data cell.")
            expected = ["from forge.lab.handoff import reopen as _forge_reopen"]
            if len(body) == 3:
                expected.insert(0, "from IPython.display import display")
            value = body[-1].value
            if (
                not isinstance(value, ast.Await)
                or not isinstance(value.value, ast.Call)
                or not value.value.args
                or not isinstance(value.value.args[0], ast.Constant)
                or not isinstance(value.value.args[0].value, str)
                or [ast.unparse(stmt) for stmt in body[:-1]] != expected
                or ast.unparse(body[-1])
                != f"research_project, research_inputs = await _forge_reopen({value.value.args[0].value!r})"
            ):
                raise FinThesisError("Keep the generated setup cell intact or remove it manually.")
            if len(body) == 3:
                cell.update(id="display-import", source=expected[0])
            else:
                data["cells"].remove(cell)
        raw = json.dumps(data).encode()
    cleaned = templates.clean_notebook(raw)
    cells = cast(list[dict[str, Any]], cleaned["cells"])
    modules = {
        name
        for cell in cells
        if cell["cell_type"] == "code"
        for name in portable.imports("".join(cell["source"]))
    }
    text = json.dumps(cleaned, ensure_ascii=False, indent=1)
    if "forge.lab.handoff import reopen" in text:
        raise FinThesisError("Replace custom data bindings before publishing.")
    return text, sorted(modules)


def _clean(raw: bytes, editor: Editor, rebind: bool) -> tuple[str, list[str]]:
    templates.check_size(raw)
    if editor == "marimo":
        text = portable.native(raw, rebind=rebind)
        modules = portable.imports(text)
    else:
        try:
            text, modules = _jupyter(raw, rebind)
        except (
            ValueError,
            SyntaxError,
            KeyError,
            TypeError,
            RecursionError,
            AttributeError,
        ) as exc:
            raise FinThesisError("Check the Jupyter notebook and its setup cell.") from exc
    portable.check_text(text)
    templates.check_size(text.encode())
    return text, modules


def preview(item: templates.Notebook, editor: Editor) -> str:
    return _clean(source(item), editor, False)[0]


def _available(
    paths: ProjectPaths,
    project: projects.Project | None,
    options: GalleryOptions,
    incoming: int = 0,
    version: str = "1.0.0",
) -> None:
    items = templates.inventory(
        paths,
        project if options.scope == "project" else None,
        editor=options.editor,
        incoming_bytes=incoming,
    )
    if any(
        item.scope == options.scope
        and item.descriptor.template.name == options.name
        and item.descriptor.template.version == version
        for item in items
    ):
        raise FinThesisError("Template name is already in use for this scope and editor.")


def start(paths: ProjectPaths, options: GalleryOptions) -> GalleryDraft:
    project = _project(paths, options)
    if not project:
        raise FinThesisError("Choose a project to hold your editable draft.")
    if not options.edit:
        _available(paths, project, options)
    if options.preferred_environment:
        environments.interpreter(paths, options.preferred_environment)
    stem = "template-" + options.name[:56] + "-" + uuid4().hex[:10]
    if options.reference:
        item = lookup(paths, project, options)
        text = preview(item, options.editor)
        # Bind the workspace only in the editable copy.
        if options.editor == "marimo":
            text = portable.render(
                text.encode(),
                project.id,
                item.reference,
                item.fingerprint,
                item.descriptor.resolve({}),
                None,
                bound=[
                    key for key, spec in item.descriptor.parameters.items() if spec.bind_literal
                ],
            )
        path = (
            project.directory
            / "notebooks"
            / (stem + (".py" if options.editor == "marimo" else ".ipynb"))
        )
        with ExitStack() as stack:
            projects.checked_directory(stack, project)
            folder = projects.open_directory(stack, path.parent, create=True)
            projects.publish_exclusive(folder, path.name, text)
    elif options.edit:
        raise FinThesisError("Choose a personal template to edit.")
    else:
        path = editors.notebook(paths, project.id, stem, options.editor)
    draft = GalleryDraft(**options.model_dump(), notebook="notebooks/" + path.name)
    with ExitStack() as stack:
        projects.checked_directory(stack, project)
        folder = projects.open_directory(stack, project.directory / ".template-drafts", create=True)
        projects.publish_exclusive(folder, path.name + ".json", draft.model_dump_json())
    if options.preferred_environment:
        environments.assign(paths, project, options.preferred_environment, path.name)
    return draft


def drafts(project: projects.Project) -> list[GalleryDraft]:
    result: list[GalleryDraft] = []
    root = project.directory / ".template-drafts"
    with ExitStack() as stack:
        projects.checked_directory(stack, project)
        try:
            fd = projects.open_directory(stack, root)
        except FileNotFoundError:
            return []
        names = set(os.listdir(fd))
        for filename in editors.notebooks(project):
            name = filename + ".json"
            if name in names:
                draft = GalleryDraft.model_validate_json(templates.read_source(root / name))
                if str(draft.project) == project.id and draft.notebook == "notebooks/" + filename:
                    result.append(draft)
    return result


def _target(project: projects.Project | None, paths: ProjectPaths, scope: Scope) -> Path:
    if project and scope == "project":
        return project.directory / "templates"
    return templates.workspace(paths)


def _entry(root: Path, item: templates.Notebook) -> str:
    path = Path(item.location)
    if item.scope == "builtin":
        raise FinThesisError("Built-in templates are read-only.")
    if path.parent == root:
        return path.name
    if path.parent.parent.parent != root:
        raise FinThesisError("Choose the original template scope.")
    return path.parent.parent.name


def _persist(
    root: Path,
    item: templates.Notebook | None,
    descriptor: contracts.Descriptor,
    text: str,
    editor: Editor,
) -> None:
    raw = tomlkit.dumps(descriptor.model_dump(exclude_none=True))
    with ExitStack() as stack:
        parent = projects.open_directory(stack, root, create=True)
        # Publish the descriptor last. Incomplete directories have no public identity.
        folder_name = descriptor.template.name + "-" + uuid4().hex
        os.mkdir(folder_name, 0o700, dir_fd=parent)
        folder = projects.open_directory(stack, root / folder_name)
        content = projects.open_directory(stack, root / folder_name / "files", create=True)
        projects.publish_exclusive(
            content, "source.py" if editor == "marimo" else "source.ipynb", text
        )
        original = _entry(root, item) if item else None
        saved = "." + uuid4().hex + ".replaced"
        archive = (
            projects.open_directory(stack, root.parent / ".template-history", create=True)
            if original
            else None
        )
        if original:
            os.rename(original, saved, src_dir_fd=parent, dst_dir_fd=archive)
        try:
            projects.publish_exclusive(folder, "template.toml", raw)
        except BaseException:
            if original:
                os.rename(saved, original, src_dir_fd=archive, dst_dir_fd=parent)
            raise


def describe(paths: ProjectPaths, options: GalleryOptions) -> None:
    """Replace a personal template's metadata. Its notebook source is unchanged."""
    project = _project(paths, options)
    item = lookup(paths, project, options)
    root = _target(project, paths, options.scope)
    _entry(root, item)
    if options.preferred_environment:
        environments.interpreter(paths, options.preferred_environment)
    descriptor = item.descriptor.model_copy(deep=True)
    info = descriptor.template
    info.description = options.description
    info.tags = options.tags
    info.topic = options.category
    info.preferred_environment = options.preferred_environment
    portable.check_text(descriptor.model_dump_json())
    _persist(root, item, descriptor, item.source.decode(), options.editor)


def change(paths: ProjectPaths, options: GalleryOptions, *, rename: str | None = None) -> None:
    project = _project(paths, options)
    item = lookup(paths, project, options)
    root = _target(project, paths, options.scope)
    entry = _entry(root, item)
    if rename is None:
        with ExitStack() as stack:
            if project:
                projects.checked_directory(stack, project)
            fd = projects.open_directory(stack, root)
            archive = projects.open_directory(stack, root.parent / ".template-history", create=True)
            os.rename(entry, "." + uuid4().hex + ".removed", src_dir_fd=fd, dst_dir_fd=archive)
    else:
        descriptor = item.descriptor.model_copy(deep=True)
        descriptor.template.name = templates.plain_descriptor(rename).template.name
        _available(
            paths,
            project,
            options.model_copy(update={"name": rename}),
            version=descriptor.template.version,
        )
        _persist(root, item, descriptor, item.source.decode(), options.editor)


def publish(paths: ProjectPaths, options: GallerySubmission) -> GalleryReview:
    project = _project(paths, options)
    if not options.edit:
        _available(paths, project, options)
    if options.preferred_environment:
        environments.interpreter(paths, options.preferred_environment)
    original = lookup(paths, project, options) if options.reference else None
    if options.edit and not original:
        raise FinThesisError("Choose an existing template to edit.")
    if options.notebook and not options.upload and project:
        if options.notebook not in {"notebooks/" + n for n in editors.notebooks(project)}:
            raise FinThesisError("Choose a project notebook.")
        if not options.notebook.endswith(".py" if options.editor == "marimo" else ".ipynb"):
            raise FinThesisError("Editor and notebook extension differ.")
        raw = templates.read_source(project.directory / options.notebook)
    elif options.upload and not options.notebook:
        raw = options.upload.encode()
    elif original and not options.upload and not options.notebook:
        raw = source(original)
    else:
        raise FinThesisError("Choose one notebook source.")
    text, dependencies = _clean(raw, options.editor, options.rebind)
    descriptor = (
        original.descriptor.model_copy(deep=True)
        if original
        else templates.plain_descriptor(options.name)
    )
    info = descriptor.template
    info.name = options.name
    info.description = options.description
    info.tags = options.tags
    info.topic = options.category
    info.preferred_environment = options.preferred_environment
    if not options.edit:
        info.version = "1.0.0"
    if not original:
        descriptor.dependencies = contracts.Dependencies(python=dependencies)
    elif options.edit:
        descriptor.dependencies.python = list(
            dict.fromkeys([*descriptor.dependencies.python, *dependencies])
        )
        descriptor = contracts.Descriptor.model_validate(descriptor.model_dump())
    available = portable.candidates(text, native=options.editor == "marimo")
    for key in options.parameterize:
        if key not in available:
            raise FinThesisError("Choose only unique scalar assignments from this notebook.")
        descriptor.parameters[key] = available[key]
    if len(descriptor.parameters) > 64 or any(
        spec.bind_literal and key not in available for key, spec in descriptor.parameters.items()
    ):
        raise FinThesisError("Check parameter count and literal assignments before publishing.")
    if any(sensitive_field(key) for key in descriptor.parameters):
        raise FinThesisError("Credentials cannot be template parameters.")
    portable.check_text(descriptor.model_dump_json())
    digest = hashlib.sha256(
        options.model_dump_json(exclude={"confirm"}).encode() + b"\0" + text.encode()
    ).hexdigest()
    result = GalleryReview(
        digest=digest,
        source=text,
        dependencies=dependencies,
        parameters=list(descriptor.parameters),
        candidates=sorted(available),
        binding="Review new inputs through Datasets → Use in Research."
        if "research_inputs" in text
        else "No generated dataset binding.",
    )
    if not options.confirm:
        return result
    if digest != options.confirm:
        raise FinThesisError("The notebook or options changed. Review the current source.")
    if not options.edit:
        _available(
            paths,
            project,
            options,
            len(text.encode())
            + len(tomlkit.dumps(descriptor.model_dump(exclude_none=True)).encode()),
        )
    _persist(
        _target(project, paths, options.scope),
        original if options.edit else None,
        descriptor,
        text,
        options.editor,
    )
    if project and options.notebook.startswith("notebooks/template-"):
        with ExitStack() as stack:
            try:
                fd = projects.open_directory(stack, project.directory / ".template-drafts")
                os.unlink(Path(options.notebook).name + ".json", dir_fd=fd)
            except FileNotFoundError:
                pass
    return result
