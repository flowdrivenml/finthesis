"""Quick notebooks without choosing a project, in one managed project.

The project is recognized by the marker in its descriptor, never by its name.
Its notebooks carry no project reference, so they can be moved later.
"""

from contextlib import ExitStack, suppress
from itertools import count
from os import mkdir
from pathlib import Path

from forge.lab import environments, projects
from forge.lab.editors import Editor
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

KIND = "scratchpad"
_MARIMO = """import marimo

app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _():
    # Start here.
    notes = ""
    return (notes,)


if __name__ == "__main__":
    app.run()
"""


def is_scratchpad(project: projects.Project) -> bool:
    return projects.configuration(project)["project"].get("kind") == KIND


def find(paths: ProjectPaths) -> projects.Project | None:
    found = [p for p in projects.discover(paths).projects if is_scratchpad(p)]
    return min(found, key=lambda p: p.name) if found else None


def ensure(paths: ProjectPaths) -> projects.Project:
    """Caller owns the workspace. A user's own "scratchpad" project is left alone."""
    if existing := find(paths):
        return existing
    for number in count(1):
        name = KIND if number == 1 else f"{KIND}-{number}"
        if (
            not (projects.root(paths) / name).exists()
            and not (projects.root(paths) / name).is_symlink()
        ):
            return projects.initialize(paths, name, description="Quick notebooks.", kind=KIND)
    raise FinThesisError("Cannot create the Scratchpad.")  # pragma: no cover


def publish(project: projects.Project, name: str, source: str) -> Path:
    """Write one new marimo notebook into a project without overwriting."""
    projects.validate_name(name)
    path = project.directory / "notebooks" / f"{name}.py"
    with ExitStack() as stack:
        parent = projects.checked_directory(stack, project)
        with suppress(FileExistsError):
            mkdir("notebooks", dir_fd=parent)
        folder = projects.open_directory(stack, path.parent)
        projects.publish_exclusive(folder, path.name, source)
    return path


def create(
    paths: ProjectPaths, name: str, editor: Editor, environment: str = ""
) -> tuple[projects.Project, Path]:
    """Caller owns the workspace. Publish one plain notebook without overwriting."""
    projects.validate_name(name)
    project = ensure(paths)
    chosen = environment or environments.selected(project)
    with environments.lease(paths, chosen):
        if editor == "jupyter":
            path = projects.notebook(paths, project.id, name)
        else:
            path = publish(project, name, _MARIMO)
        if environment:
            environments.assign(paths, project, environment, path.name)
    return project, path
