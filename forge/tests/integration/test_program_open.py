"""Opening a program's code, and the guide for coding agents."""

import re
from pathlib import Path

import pytest

from forge.datastore.store import Store
from forge.lab import projects
from forge.lab.programs import guide, manifest, starters
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import open_code
from forge.studio.apps import catalogue, discovery, launch

from .programs_data import BARS, add_bars, workspace
from .programs_data import project as new_project


@pytest.fixture
def context(tmp_path: Path) -> ApplicationContext:
    return workspace(tmp_path / "checkout")


@pytest.fixture
def bars(context: ApplicationContext) -> Path:
    return add_bars(context)


@pytest.fixture
def project(context: ApplicationContext) -> projects.Project:
    return new_project(context)


def installed(*ids: str) -> discovery.Scan:
    listed = {tool.id: tool for tool in catalogue.load().tools}
    return discovery.Scan(
        tools={i: discovery.Found(tool=listed[i], program=f"/usr/bin/{i}") for i in ids}
    )


def test_each_app_is_started_in_its_own_way() -> None:
    folder, file = Path("/p/a b"), Path("/p/a b/src/main.rs")

    def words(tool: str, line: int | None = 42) -> list[str]:
        return open_code.words(tool, [tool], folder, file, line, 7)

    assert words("vscode") == ["vscode", "--new-window", "/p/a b", "--goto", f"{file}:42:7"]
    assert words("cursor", None) == ["cursor", "--new-window", "/p/a b", str(file)]
    assert words("zed") == ["zed", "/p/a b", f"{file}:42:7"]
    assert words("neovim") == ["neovim", "+call cursor(42, 7)", str(file)]
    assert words("pycharm") == ["pycharm", "/p/a b", "--line", "42", "--column", "7", str(file)]
    assert words("claude-code") == ["claude-code"]


def test_only_apps_that_are_here_and_fit(
    context: ApplicationContext,
    bars: Path,
    project: projects.Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DISPLAY", ":0")
    started: list[launch.Launch] = []
    monkeypatch.setattr(launch, "start", started.append)
    scan = installed("vscode", "pycharm", "claude-code")
    identity = starters.create(project, starters.plan("rust", "fast", {"bars": BARS}))
    program = manifest.find(project, identity)
    assert [a.id for a in open_code.apps(context, scan, "rust")] == ["vscode", "claude-code"]
    assert open_code.main_file(program) == "src/main.rs"

    open_code.open_in(context, scan, project, program, "vscode", "src/main.rs", 3, 5)
    assert started[-1].folder == program.folder
    assert started[-1].command[-1] == f"{program.folder / 'src/main.rs'}:3:5"
    assert [a.favorite for a in open_code.apps(context, scan, "rust")] == [True, False]
    assert not any(a.favorite for a in open_code.apps(context, scan, "sql"))

    # An agent starts in the project, where its guide is.
    open_code.open_in(context, scan, project, program, "claude-code")
    assert started[-1].folder == project.directory
    assert started[-1].command[-1] == "/usr/bin/claude-code"

    for app, file in (("pycharm", ""), ("zed", ""), ("vscode", "../../project.toml")):
        with pytest.raises(FinThesisError):
            open_code.open_in(context, scan, project, program, app, file)
    assert len(started) == 2
    # Nothing was written into the program's folder.
    assert not (program.folder / ".vscode").exists()


@pytest.mark.parametrize("before", [None, "", "# Mine\n\nKeep this.", "# Mine\r\n", "a\n\n"])
def test_the_guide_adds_one_part_and_removes_only_it(
    context: ApplicationContext, bars: Path, project: projects.Project, before: str | None
) -> None:
    starters.create(project, starters.plan("sql", "hours", {"bars": BARS}))
    store = Store(context.paths, testing=True)
    file = project.directory / "AGENTS.md"
    if before is not None:
        file.write_bytes(before.encode())
    changes = guide.plan(project, store)
    assert [c.file for c in changes] == ["AGENTS.md", "CLAUDE.md"]
    assert not (project.directory / "CLAUDE.md").exists()
    with pytest.raises(FinThesisError, match="changed since"):
        guide.apply(project, store, "not what was shown")
    guide.apply(project, store, guide.digest(changes))

    text = file.read_bytes().decode()
    assert text.startswith(before or "") and text.count("finthesis:guide start") == 1
    assert BARS in text and "`close` (decimal): last price of the bar" in text
    assert 'ft run "hours"' in text
    assert (project.directory / "CLAUDE.md").read_text().count("@AGENTS.md") == 1
    # No paths of this computer and no rows.
    assert str(context.paths.root) not in text and "demo/btc-usdt," not in text
    assert not re.search(r"\b100\.0", text)
    assert guide.plan(project, store) == []

    file.write_bytes(file.read_bytes() + b"written later\n")
    guide.remove(project)
    assert file.read_bytes() == (before or "").encode() + b"written later\n"
    assert not (project.directory / "CLAUDE.md").exists()
    assert guide.present(project) == []


def test_the_guide_leaves_links_that_leave_the_project(
    context: ApplicationContext, project: projects.Project, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("not ours")
    (project.directory / "AGENTS.md").symlink_to(outside)
    with pytest.raises(FinThesisError, match="leaves the project"):
        guide.plan(project, Store(context.paths, testing=True))
    assert outside.read_text() == "not ours"


def test_one_file_that_is_both(context: ApplicationContext, project: projects.Project) -> None:
    (project.directory / "AGENTS.md").write_text("x\n")
    (project.directory / "CLAUDE.md").symlink_to("AGENTS.md")
    store = Store(context.paths, testing=True)
    assert [c.file for c in guide.plan(project, store)] == ["AGENTS.md"]
