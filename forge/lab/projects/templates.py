"""Read-only notebook template discovery and exclusive R01 publication."""

import hashlib
import json
import os
import stat
import tomllib
from contextlib import ExitStack
from dataclasses import dataclass
from importlib import import_module
from itertools import islice
from pathlib import Path
from typing import Literal, cast

from pydantic import Field

from forge.lab import reactive
from forge.lab.editors import Editor
from forge.lab.projects import (
    RESEARCH_KERNEL,
    Project,
    checked_directory,
    open_directory,
    portable,
    publish_exclusive,
    resolve,
    validate_name,
)
from forge.shared import templates
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.shared.templates import Descriptor, Identity

_CATEGORY = "research/notebooks"
_LIMIT = 8 * 1024 * 1024
_BUILTIN_BLANK: dict[str, object] = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {"kernelspec": RESEARCH_KERNEL},
    "cells": [
        {
            "cell_type": "code",
            "id": "analysis",
            "metadata": {},
            "source": "",
            "outputs": [],
            "execution_count": None,
        },
    ],
}
_BUILTIN: dict[str, object] = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {"kernelspec": RESEARCH_KERNEL},
    "cells": [
        {
            "cell_type": "markdown",
            "id": "question",
            "metadata": {},
            "source": "# Exploration\n\nDescribe your inputs.",
        },
        {
            "cell_type": "code",
            "id": "analysis",
            "metadata": {},
            "source": "",
            "outputs": [],
            "execution_count": None,
        },
    ],
}
_BUILTIN_OPTIMIZE: dict[str, object] = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {"kernelspec": RESEARCH_KERNEL},
    "cells": [
        {
            "cell_type": "markdown",
            "id": "intro",
            "metadata": {},
            "source": "# Optimize and track\n\nDefine your objective below and run explicitly using a managed study (`forge.lab.optimization.sessions.open_study`). When opened from Studio, MLflow tracking is configured automatically.",
        },
        {
            "cell_type": "code",
            "id": "objective",
            "metadata": {},
            "source": "def objective(trial):\n    raise NotImplementedError('Define your evaluation metric inside objective(trial).')\n",
            "outputs": [],
            "execution_count": None,
        },
    ],
}


class Notebook(templates.Template):
    source: bytes = Field(exclude=True, repr=False)
    location: str = Field(exclude=True, repr=False)


def _encode(data: object) -> str:
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_size(data: bytes) -> None:
    if len(data) > _LIMIT:
        raise FinThesisError("Template file exceeds 8 MiB.")


def read_source(path: Path) -> bytes:
    if ".." in path.parts:
        raise FinThesisError("Invalid source path.")
    with ExitStack() as stack:
        parent = open_directory(stack, path.parent)
        fd = os.open(path.name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise FinThesisError("Expected a regular template file.")
            data = stream.read(_LIMIT + 1)
            check_size(data)
            return data


def plain_descriptor(name: str) -> Descriptor:
    try:
        return Descriptor(
            schema_version=1, template=Identity(name=name, version="1.0.0", category=_CATEGORY)
        )
    except ValueError as exc:
        raise FinThesisError(
            "Invalid plain notebook template name. Use up to 96 ASCII letters, digits, "
            "underscores or hyphens, starting with a letter or digit."
        ) from exc


def workspace(paths: ProjectPaths) -> Path:
    return paths.root / "research/templates/notebooks"


def inventory(
    paths: ProjectPaths,
    project: Project | None,
    *,
    incoming_bytes: int = 0,
    editor: Editor = "jupyter",
) -> list[Notebook]:
    if editor == "marimo":
        result = [
            Notebook(
                scope="builtin",
                descriptor=descriptor,
                source=body,
                fingerprint=_digest(descriptor.model_dump_json().encode() + b"\0" + body),
                location="builtin/marimo",
            )
            for descriptor, body in reactive.inventory()
        ]
    else:
        result = [
            Notebook(
                scope="builtin",
                descriptor=plain_descriptor(name),
                source=(raw := _encode(doc).encode()),
                fingerprint=_digest(raw),
                location="builtin",
            )
            for name, doc in (
                ("exploration", _BUILTIN),
                ("blank", _BUILTIN_BLANK),
                ("optimize", _BUILTIN_OPTIMIZE),
            )
        ]
    extension = ".py" if editor == "marimo" else ".ipynb"
    roots: list[tuple[Literal["workspace", "project"], Path]] = [("workspace", workspace(paths))]
    if project:
        roots.append(("project", project.directory / "templates"))
    remaining = 32 * 1024 * 1024 - max(0, incoming_bytes)
    for scope, root in roots:
        with ExitStack() as stack:
            try:
                fd = open_directory(stack, root)
            except FileNotFoundError:
                continue
            with os.scandir(fd) as entries:
                names = sorted(entry.name for entry in islice(entries, 257))
            importing = incoming_bytes > 0 and root == roots[-1][1]
            if len(names) > 256 or (importing and len(names) == 256):
                raise FinThesisError("Too many entries in the template directory.")
            for name in names:
                path = root / name
                if name.startswith("."):
                    continue
                mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                if stat.S_ISLNK(mode):
                    raise FinThesisError(f"Linked template entry: {name}")
                raw = b""
                if stat.S_ISDIR(mode):
                    try:
                        raw = read_source(path / "template.toml")
                    except FileNotFoundError:
                        continue
                    try:
                        descriptor = Descriptor.model_validate(tomllib.loads(raw.decode()))
                    except (ValueError, RecursionError, FinThesisError) as exc:
                        raise FinThesisError(f"Invalid template descriptor in {name}.") from exc
                    if descriptor.template.category != _CATEGORY:
                        raise FinThesisError("Expected research/notebooks template.")
                    with ExitStack() as folder_stack:
                        folder = open_directory(folder_stack, path / "files")
                        with os.scandir(folder) as entries:
                            files = [entry.name for entry in islice(entries, 2)]
                    if len(files) != 1 or not files[0].endswith((".ipynb", ".py")):
                        raise FinThesisError("Expected one notebook in files/.")
                    path = path / "files" / files[0]
                elif path.suffix == extension:
                    descriptor = plain_descriptor(path.stem)
                else:
                    continue
                if path.suffix != extension:
                    continue
                source = read_source(path)
                remaining -= len(source) + len(raw)
                if remaining < 0:
                    raise FinThesisError("Template inventory exceeds 32 MiB.")
                result.append(
                    Notebook(
                        scope=scope,
                        descriptor=descriptor,
                        source=source,
                        fingerprint=_digest(raw + b"\0" + source),
                        location=str(path),
                    )
                )
    return result


def unique(items: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("Duplicate notebook field")
    return data


def _validate_document(document: object) -> None:
    try:
        nbformat = import_module("nbformat")
    except ImportError as exc:
        raise FinThesisError("Install the Forge lab group to validate notebook templates.") from exc
    try:
        nbformat.validate(document)
    except (nbformat.ValidationError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise FinThesisError("Invalid notebook template.") from exc


def clean_notebook(source: bytes) -> dict[str, object]:
    try:
        data: object = json.loads(source.decode(), object_pairs_hook=unique)
        if not isinstance(data, dict):
            raise ValueError("Invalid notebook")
        doc = cast(dict[str, object], data)
        if (
            doc.get("nbformat") != 4
            or type(doc.get("nbformat_minor")) is not int
            or doc["nbformat_minor"] not in range(6)
            or not isinstance(doc["cells"], list)
            or not isinstance(doc["metadata"], dict)
        ):
            raise ValueError("Expected notebook format 4")
        cells = cast(list[dict[str, object]], doc["cells"])
        metadata = cast(dict[str, object], doc["metadata"])
        doc["metadata"] = {k: metadata[k] for k in ("kernelspec", "language_info") if k in metadata}
        seen: set[str] = set()
        for index, cell in enumerate(cells):
            identifier = cell.setdefault("id", f"cell-{index}")
            if not isinstance(identifier, str) or identifier in seen:
                raise ValueError("Invalid or duplicate cell ID")
            if identifier == "forge-data":
                raise FinThesisError("Remove project-bound forge-data setup before import.")
            seen.add(identifier)
            meta = cast(dict[str, object], cell["metadata"])
            cell["metadata"] = {k: meta[k] for k in ("tags", "slideshow") if k in meta}
            if cell["cell_type"] == "code":
                cell.update(outputs=[], execution_count=None)
        doc["nbformat_minor"] = 5
        _encode(doc)
        _validate_document(doc)
        for cell in cells:
            portable.check_text("".join(cast(str | list[str], cell["source"])))
        return doc
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise FinThesisError("Invalid notebook template.") from exc


def _prepared(item: Notebook) -> dict[str, object]:
    doc = clean_notebook(item.source)
    if any(not p.bind_literal for p in item.descriptor.parameters.values()):
        meta = cast(dict[str, object], doc["metadata"])
        kernel = cast(dict[str, object], meta.get("kernelspec", {}))
        cells = cast(list[dict[str, object]], doc["cells"])
        if kernel.get("language") != "python" or any(c["id"] == "forge-inputs" for c in cells):
            raise FinThesisError("Expected a Python notebook with a free forge-inputs cell ID.")
    return doc


def validate(item: Notebook) -> None:
    if item.location == "builtin/marimo":
        return
    if item.location.endswith(".py"):
        portable.native(item.source)
    else:
        _prepared(item)


def create(paths: ProjectPaths, project: Project | None, name: str, source: Path) -> Path:
    descriptor = plain_descriptor(name)
    if source.suffix not in (".ipynb", ".py"):
        raise FinThesisError("Import a native .py or .ipynb notebook.")
    raw = read_source(source.absolute())
    if source.suffix == ".py":
        content = portable.native(raw)
    else:
        content = _encode(clean_notebook(raw))
    portable.check_text(content)
    rendered = content.encode()
    check_size(rendered)
    root = project.directory / "templates" if project else workspace(paths)
    scope = "project" if project else "workspace"
    if any(
        item.scope == scope
        and item.descriptor.template.name == descriptor.template.name
        and item.descriptor.template.version == "1.0.0"
        for item in inventory(
            paths,
            project,
            incoming_bytes=len(rendered),
            editor="marimo" if source.suffix == ".py" else "jupyter",
        )
    ):
        raise FinThesisError("Template already exists.")
    with ExitStack() as stack:
        if project:
            checked_directory(stack, project)
        fd = open_directory(stack, root, create=True)
        publish_exclusive(fd, name + source.suffix, content)
    return root / (name + source.suffix)


@dataclass(frozen=True)
class Preview:
    notebook: Path
    reference: str
    fingerprint: str
    preview: str
    cells: int
    parameters: dict[str, templates.Scalar]
    dependencies: dict[str, object]


def _jupyter(
    item: Notebook, params: dict[str, templates.Scalar], selection: str | None, *, managed: bool
) -> tuple[str, int]:
    doc = _prepared(item)
    cells = cast(list[dict[str, object]], doc["cells"])
    meta = cast(dict[str, object], doc["metadata"])
    meta["finthesis"] = {
        "template": item.reference,
        "fingerprint": item.fingerprint,
        "parameters": params,
    }
    assignments = {
        k: v for k, v in params.items() if not item.descriptor.parameters[k].bind_literal
    }
    if assignments:
        cells.insert(
            0,
            {
                "cell_type": "code",
                "metadata": {},
                "id": "forge-inputs",
                "source": "".join(f"{key} = {value!r}\n" for key, value in assignments.items()),
                "outputs": [],
                "execution_count": None,
            },
        )
    if managed or selection is not None:
        kernel = cast(dict[str, object], meta.get("kernelspec", {}))
        language = cast(dict[str, object], meta.get("language_info", {}))
        declared = [str(x).casefold() for x in (kernel.get("language"), language.get("name")) if x]
        if not declared or any(name != "python" for name in declared):
            raise FinThesisError("Choose a Python notebook template for the managed kernel.")
        meta["kernelspec"] = RESEARCH_KERNEL
    if selection is not None:
        display_import = ""
        if item.scope == "builtin":
            display_import = "from IPython.display import display\n\n"
            cells[0]["source"] = (
                "# Exploration\n\nWhich instruments and intervals are present? Run the setup above to reopen the reviewed inputs."
            )
            cells[1]["source"] = (
                "# Sample the first member of up to eight reviewed groups.\n"
                "# No match in this prefix does not establish a gap.\n"
                "for group in research_inputs[:8]:\n"
                "    rows = group[0]\n"
                "    display(rows.request)\n"
                '    display(rows.head(5, columns=["instrument_id"], input_rows=4096))'
            )
            cells.append(
                {
                    "cell_type": "markdown",
                    "metadata": {},
                    "id": "observations",
                    "source": "## Observations\n\nRecord gaps and assumptions before drawing conclusions.",
                }
            )
        if {"research_project", "research_inputs"} & item.descriptor.parameters.keys():
            raise FinThesisError("Reserved research parameter name.")
        cells.insert(
            0,
            {
                "cell_type": "code",
                "metadata": {},
                "id": "forge-data",
                "source": (
                    f"{display_import}from forge.lab.handoff import reopen as _forge_reopen\n\n"
                    # pylsp checks a virtual Python module. IPython supports top-level await.
                    "research_project, research_inputs = await _forge_reopen(  # noqa: F704\n"
                    f"{reactive.selection_literal(selection, indent=4)}\n"
                    ")\n"
                ),
                "outputs": [],
                "execution_count": None,
            },
        )
    _validate_document(doc)
    return _encode(doc), len(cells)


def generate(
    paths: ProjectPaths,
    selector: str,
    name: str,
    reference: str,
    inputs: dict[str, object],
    confirm: str | None = None,
    *,
    selection: str | None = None,
    editor: Editor = "jupyter",
    managed: bool = False,
) -> Preview:
    validate_name(name)
    project = resolve(paths, selector)
    item = templates.resolve(inventory(paths, project, editor=editor), reference)
    params = item.descriptor.resolve(inputs)
    reviewed_item = item
    bound = {k: v for k, v in params.items() if item.descriptor.parameters[k].bind_literal}
    if bound:
        body = portable.apply(item.source.decode(), bound, native=editor == "marimo")
        item = item.model_copy(update={"source": body.encode()})
    if editor == "marimo":
        args = (item.source, project.id, item.reference, item.fingerprint, params, selection)
        content = (
            reactive.render(*args)
            if item.scope == "builtin"
            else portable.render(*args, bound=bound.keys())
        )
        count = content.count("\n@app.cell")
        extension = ".py"
    else:
        content, count = _jupyter(item, params, selection, managed=managed)
        extension = ".ipynb"
    check_size(content.encode())
    dest = project.directory / "notebooks" / (name + extension)
    token = _digest(_encode([project.id, str(dest), item.location, content]).encode())
    with ExitStack() as stack:
        fd = checked_directory(stack, project)
        if confirm is not None:
            if (
                confirm != token
                or resolve(paths, selector) != project
                or templates.resolve(inventory(paths, project, editor=editor), reference)
                != reviewed_item
            ):
                raise FinThesisError("Stale template preview. Preview again.")
            try:
                os.mkdir("notebooks", dir_fd=fd)
            except FileExistsError:
                pass
        try:
            folder = os.open("notebooks", os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            if confirm is not None:
                raise
        else:
            stack.callback(os.close, folder)
            if confirm is not None:
                publish_exclusive(folder, dest.name, content)
            elif dest.name in os.listdir(folder):
                raise FinThesisError("Notebook already exists.")
    return Preview(
        dest,
        item.reference,
        item.fingerprint,
        token,
        count,
        params,
        item.descriptor.dependencies.model_dump(),
    )
