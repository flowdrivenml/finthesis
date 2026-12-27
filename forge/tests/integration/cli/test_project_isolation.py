"""A real install: one imported project's packages reach nothing else. Uses the network."""

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

from forge.lab import projects as research
from forge.lab.environments.selection import interpreter, selected
from forge.lab.projects import imported, runnable
from forge.shared.paths import ProjectPaths

from .test_project_import import run

pytestmark = pytest.mark.network


def has(python: Path | str, module: str) -> bool:
    command = [str(python), "-I", "-c", f"import {module}"]
    return subprocess.run(command, capture_output=True).returncode == 0


def test_installing_in_one_project_changes_nothing_else(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    paths = ProjectPaths(root, root / "data")
    projects: list[research.Project] = []
    for name, requirement in (("first", "cowsay\n"), ("second", "")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "requirements.txt").write_text(requirement)
        (folder / "note.ipynb").write_text("{}")
        projects.append(run(paths, imported.ImportSource(path=str(folder))))
    for project in projects:
        plan = runnable.review(paths, project, runnable.ImportChoices())
        assert not plan.problem, plan.problem
        runnable.install(paths, project, runnable.ImportChoices(), plan.digest, print)
    first, second = (interpreter(paths, selected(p)) for p in projects)
    assert first != second and str(root) in str(first)
    assert has(first, "cowsay")
    assert not has(second, "cowsay") and not has(sys.executable, "cowsay")
    assert find_spec("cowsay") is None
    source = imported.files_root(projects[0])
    assert (source / "requirements.txt").read_text() == "cowsay\n"
