"""Shared notebook discovery and creation. Never import project source to inspect it."""

import ast
from pathlib import Path
from typing import Literal

from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

type Editor = Literal["marimo", "jupyter"]


def _marimo(path: Path) -> bool:
    from forge.lab.projects.templates import read_source

    try:
        return marimo_source(read_source(path))
    except (FinThesisError, OSError, SyntaxError, RecursionError, ValueError):
        return False


def marimo_source(source: bytes) -> bool:
    """Identify a native marimo app without importing Python code."""
    tree = ast.parse(source)
    imported = False
    app = False
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported |= any(a.name == "marimo" and a.asname is None for a in node.names)
        elif imported and isinstance(node, ast.Assign):
            app = app or (
                any(isinstance(t, ast.Name) and t.id == "app" for t in node.targets)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr == "App"
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id == "marimo"
            )
        elif app and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for decorator in node.decorator_list:
                target = decorator.func if isinstance(decorator, ast.Call) else decorator
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr in {"cell", "function", "class_definition"}
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "app"
                ):
                    return True
    return False


def notebooks(project: projects.Project) -> list[str]:
    return [
        name
        for name in projects.notebooks(project, include_python=True)
        if name.endswith(".ipynb") or _marimo(project.directory / "notebooks" / name)
    ]


def notebook(
    paths: ProjectPaths,
    selector: str,
    name: str,
    editor: Editor,
    template: str | None = None,
    *,
    parameters: dict[str, object] | None = None,
) -> Path:
    """Create one standalone notebook, rechecking the template before exclusive publication."""
    from forge.lab.projects import templates

    if editor == "jupyter" and template is None and not parameters:
        return projects.notebook(paths, selector, name)
    reference = template or ("blank" if editor == "marimo" else "exploration")
    args = (paths, selector, name, reference, parameters or {})
    plan = templates.generate(*args, editor=editor, managed=True)
    return templates.generate(*args, confirm=plan.preview, editor=editor, managed=True).notebook
