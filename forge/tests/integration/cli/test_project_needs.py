"""Packages are read from files as text; installing is reviewed and isolated."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from forge.lab import environments, projects
from forge.lab.environments import management
from forge.lab.projects import imported, needs, runnable
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

from .test_project_import import run


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def found(root: Path) -> dict[str, tuple[str, str]]:
    return {n.name: (n.specifier, n.source) for n in needs.detect(root).needs}


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (
            {
                "uv.lock": '[[package]]\nname="me"\nversion="1"\nsource={editable="."}\n'
                'dependencies=[{name="pandas"}]\n[[package]]\nname="pandas"\nversion="2.0.0"\n',
                "requirements.txt": "ignored\n",
            },
            {"pandas": ("==2.0.0", "uv.lock")},
        ),
        (
            {
                "poetry.lock": '[[package]]\nname="pandas"\nversion="2.1.0"\n',
                "pyproject.toml": '[tool.poetry.dependencies]\npython="^3.9"\npandas="*"\n',
            },
            {"pandas": ("==2.1.0", "poetry.lock")},
        ),
        (
            {"Pipfile.lock": '{"default": {"six": {"version": "==1.16.0"}}}'},
            {"six": ("==1.16.0", "Pipfile.lock")},
        ),
        (
            {"pyproject.toml": '[project]\ndependencies=["six>=1", "x; python_version<\'2\'"]\n'},
            {"six": (">=1", "pyproject.toml")},
        ),
        (
            {"pyproject.toml": '[tool.poetry.dependencies]\nsix="^1.2"\n'},
            {"six": ("<2,>=1.2", "pyproject.toml")},
        ),
        (
            {
                "requirements.txt": "-r more.txt\n# note\n--index-url https://x.invalid\n",
                "more.txt": "six==1.16.0  # pinned\n-e .\n",
            },
            {"six": ("==1.16.0", "more.txt")},
        ),
        (
            {"environment.yml": "name: x\ndependencies:\n  - six=1.16\n  - pip:\n    - idna\n"},
            {"six": ("==1.16.*", "environment.yml"), "idna": ("", "environment.yml")},
        ),
        (
            {"setup.cfg": "[options]\ninstall_requires =\n    six\n"},
            {"six": ("", "setup.cfg")},
        ),
        (
            {"setup.py": "R = ['six<2']\nsetup(install_requires=R)\n"},
            {"six": ("<2", "setup.py")},
        ),
    ],
)
def test_each_package_file(
    tmp_path: Path, files: dict[str, str], expected: dict[str, tuple[str, str]]
) -> None:
    assert found(write(tmp_path, files)) == expected


def test_without_a_package_file_imports_are_guesses(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    root = write(
        tmp_path / "p",
        {
            "a.py": "import os\nimport sklearn\nfrom helper import x\n",
            "helper.py": "x = 1\n",
            "setup.py": f"open({str(marker)!r}, 'w')\n",
            "broken.py": "import (\n",
            "bad.ipynb": "{",
            "pyproject.toml": "not = [toml",
        },
    )
    result = needs.detect(root)
    assert [(n.name, n.guess) for n in result.needs] == [("scikit-learn", True)]
    assert result.needs[0].source == "imported in a.py" and not marker.exists()


def test_conda_only_and_links_are_not_pip(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "environment.yml": "dependencies:\n  - python=3.8\n  - cudatoolkit\n  - pip:\n"
            "    - git+https://example.invalid/a.git\n"
        },
    )
    result = needs.detect(root)
    assert result.python == "==3.8.*" and not any(n.pip for n in result.needs)


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    root = tmp_path / "workspace"
    root.mkdir()
    return ProjectPaths(root, root / "data")


def brought(paths: ProjectPaths, tmp_path: Path, files: dict[str, str]) -> projects.Project:
    folder = write(tmp_path / "origin", files)
    return run(paths, imported.ImportSource(path=str(folder), again=True))


def solver(
    requirements: Sequence[str], constraints: Sequence[str], python: str, build: bool
) -> dict[str, str]:
    result = dict[str, str]()
    for item in requirements:
        name = item.split("=")[0].split("<")[0].split(">")[0]
        if name == "ghost":
            raise FinThesisError("Because ghost was not found in the package registry and you")
        if name == "sdist" and not build:
            raise FinThesisError("Because all versions of sdist have no usable wheels and you")
        if item == "old==0.1":
            raise FinThesisError("Because old==0.1 depends on nothing that exists")
        result[name] = "9.0"
    return result


def review(
    paths: ProjectPaths, project: projects.Project, **choices: bool
) -> runnable.ImportReview:
    return runnable.review(paths, project, runnable.ImportChoices(**choices), solve=solver)


def test_review_shows_what_cannot_be_installed(paths: ProjectPaths, tmp_path: Path) -> None:
    project = brought(
        paths,
        tmp_path,
        {"requirements.txt": "ghost\nsix\nmarimo<0.1\n", ".python-version": "3.8\n"},
    )
    plan = review(paths, project)
    status = {p.name: p.status for p in plan.packages}
    assert status == {"ghost": "unavailable", "six": "install", "marimo": "conflict"}
    assert plan.python == "3.12" and "3.8" in plan.warnings[0]
    assert "marimo" in plan.problem and plan.newer_would_work
    assert not review(paths, project, newest=True).problem


def test_building_and_newer_versions_are_asked_first(paths: ProjectPaths, tmp_path: Path) -> None:
    project = brought(paths, tmp_path, {"requirements.txt": "sdist\n"})
    plan = review(paths, project)
    assert plan.build == ["sdist"] and "runs its code" in plan.problem
    assert not review(paths, project, build=True).problem
    (imported.files_root(project) / "requirements.txt").write_text("old==0.1\n")
    plan = review(paths, project)
    assert plan.newer_would_work and plan.problem
    assert review(paths, project, newest=True).packages[0].version == "9.0"


def test_install_trust_and_delete(
    paths: ProjectPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = brought(paths, tmp_path, {"requirements.txt": "six\n", "nb.ipynb": "{}"})
    made: list[tuple[str, list[str], bool]] = []

    def create(paths: ProjectPaths, name: str, **options: object) -> object:
        made.append((name, list(options["packages"]), bool(options["allow_build"])))  # type: ignore[call-overload]
        return type("Made", (), {"id": environments.STANDARD})()

    monkeypatch.setattr(management, "create", create)
    with pytest.raises(FinThesisError, match="environment"):
        runnable.trust(project)
    with pytest.raises(FinThesisError, match="trust"):
        imported.editable(project, "source/nb.ipynb")
    with pytest.raises(FinThesisError, match="Review again"):
        runnable.install(
            paths, project, runnable.ImportChoices(), "0" * 64, lambda _: None, solve=solver
        )
    plan = review(paths, project)
    runnable.install(
        paths, project, runnable.ImportChoices(), plan.digest, lambda _: None, solve=solver
    )
    assert made == [("origin", ["six==9.0"], False)]
    runnable.trust(project)
    assert imported.editable(project, "source/nb.ipynb")
    for outside in ("source/../project.toml", "source/requirements.txt", "source/none.py"):
        with pytest.raises(FinThesisError):
            imported.editable(project, outside)
    with pytest.raises(FinThesisError, match="exact"):
        runnable.delete(paths, project, "wrong", False)
    runnable.delete(paths, project, project.name, True)
    assert not project.directory.exists() and (tmp_path / "origin" / "nb.ipynb").is_file()


def test_delete_never_touches_your_own_projects(paths: ProjectPaths) -> None:
    mine = projects.initialize(paths, "mine")
    with pytest.raises(FinThesisError, match="imported"):
        runnable.delete(paths, mine, "mine", True)
    assert mine.directory.is_dir()
