"""Importing reads a project and never runs it. No network: Git reads local folders."""

import os
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest

from forge.lab import projects
from forge.lab.projects import fetch, imported
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

MARIMO = """import marimo

app = marimo.App()


@app.cell
def _():
    open({marker!r}, "w").write("ran")
    return
"""
LINK = "https://github.com/someone/demo"


def git(folder: Path, *args: str) -> str:
    env = os.environ | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.run(
        ["git", *who, *args], cwd=folder, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def build(folder: Path, marker: Path) -> Path:
    """A repository that would leave a mark if anything in it ran."""
    folder.mkdir()
    touch = f"open({str(marker)!r}, 'w').write('ran')\n"
    (folder / "README.md").write_text("# Demo\n<img src='https://example.invalid/x.png'>\n")
    (folder / "LICENSE").write_text("MIT License\n")
    (folder / "setup.py").write_text(touch)
    (folder / "conftest.py").write_text(touch)
    (folder / ".env").write_text("KEY=secret\n")
    (folder / "nb").mkdir()
    (folder / "nb" / "live.py").write_text(MARIMO.format(marker=str(marker)))
    (folder / "nb" / "broken.ipynb").write_text("{not json")
    (folder / "data.csv").write_text("a,b\n1,2\n")
    (folder / "big.bin").write_bytes(os.urandom(4096))
    (folder / ".gitattributes").write_text("*.csv filter=mark\n")
    git(folder, "init", "--quiet", "--initial-branch=main")
    git(folder, "config", "uploadpack.allowFilter", "true")
    git(folder, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(folder, "add", "--all")
    git(folder, "commit", "--quiet", "-m", "one")
    git(folder, "tag", "v1")
    (folder / "later.txt").write_text("second\n")
    git(folder, "add", "later.txt")
    git(folder, "commit", "--quiet", "-m", "two")
    git(folder, "branch", "feature/x")
    return folder


@pytest.fixture
def paths(tmp_path: Path) -> ProjectPaths:
    root = tmp_path / "workspace"
    root.mkdir()
    return ProjectPaths(root, root / "data")


@pytest.fixture
def marker(tmp_path: Path) -> Path:
    return tmp_path / "ran"


def run(
    paths: ProjectPaths, request: imported.ImportSource, remote: str = "", cancel: bool = False
) -> projects.Project:
    stop = threading.Event()
    return imported.create(
        paths, request, lambda step: stop.set() if cancel else None, stop, remote=remote
    )


def leftovers(paths: ProjectPaths) -> list[str]:
    base = projects.root(paths)
    return [p.name for p in base.iterdir()] if base.is_dir() else []


@pytest.mark.parametrize(
    "link",
    [
        "http://github.com/a/b",
        "https://localhost/a/b",
        "https://127.0.0.1/a/b",
        "https://github.com.evil.test/a/b",
        "https://user@github.com/a/b",
        "https://github.com:8443/a/b",
        "https://github.com/a",
        "https://github.com/a/..",
        "https://github.com/a/b/tree/main/%2e%2e/x",
        "https://github.com/a/b/issues/1",
        "file:///etc",
        "https://gitlab.com/group",
        "https://gitlab.com.evil.test/a/b",
        "https://gist.github.com/someone/not-an-id",
        "https://huggingface.co/datasets/a",
        "https://colab.research.google.com/drive/1abc",
        "https://colab.research.google.com/github/a",
    ],
)
def test_bad_links_are_refused(link: str) -> None:
    with pytest.raises(FinThesisError):
        fetch.parse_link(link)


def test_link_forms() -> None:
    assert fetch.parse_link("github.com/a/b.git").url == "https://github.com/a/b"
    link = fetch.parse_link("https://github.com/a/b/blob/main/x/y.ipynb?plain=1")
    assert (link.view, link.rest) == ("blob", ("main", "x", "y.ipynb"))


@pytest.mark.parametrize(
    ("given", "address", "view", "rest"),
    [
        ("gist.github.com/someone/0a1b2c3d", "https://gist.github.com/0a1b2c3d", "", ()),
        ("https://gitlab.com/g/sub/repo.git", "https://gitlab.com/g/sub/repo", "", ()),
        (
            "https://gitlab.com/g/sub/repo/-/blob/main/x.ipynb",
            "https://gitlab.com/g/sub/repo",
            "blob",
            ("main", "x.ipynb"),
        ),
        (
            "https://colab.research.google.com/github/a/b/blob/main/n%20b.ipynb",
            "https://github.com/a/b",
            "blob",
            ("main", "n b.ipynb"),
        ),
        (
            "https://colab.research.google.com/gist/someone/0a1b2c3d",
            "https://gist.github.com/0a1b2c3d",
            "",
            (),
        ),
        (
            "https://huggingface.co/datasets/a/b/tree/main/x",
            "https://huggingface.co/datasets/a/b",
            "tree",
            ("main", "x"),
        ),
        (
            "https://huggingface.co/a/b/resolve/main/m.py",
            "https://huggingface.co/a/b",
            "blob",
            ("main", "m.py"),
        ),
    ],
)
def test_other_sites(given: str, address: str, view: str, rest: tuple[str, ...]) -> None:
    link = fetch.parse_link(given)
    assert (link.url, link.view, link.rest) == (address, view, rest)
    assert fetch.parse_link(link.source) == link


def test_clone_reads_everything_and_runs_nothing(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    project = run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    source = project.directory / "source"
    seen = imported.overview(project)
    assert project.name == "demo" and seen.record.ref == "main"
    assert seen.readme_path == "README.md" and seen.license == "MIT (from LICENSE)"
    assert any(".env" in warning for warning in seen.warnings)
    kinds = {f.path: f.kind for f in seen.files}
    assert kinds["nb/live.py"] == kinds["nb/broken.ipynb"] == "notebook"
    assert kinds["setup.py"] == "packages" and kinds["data.csv"] == "data"
    notebook = imported.view(project, "nb/live.py").notebook
    assert notebook and notebook.editor == "marimo" and notebook.total_cells == 1
    broken = imported.view(project, "nb/broken.ipynb").notebook
    assert broken and broken.diagnostics
    imported.view(project, "setup.py")
    assert not marker.exists()
    # Only the newest version, unchanged, with nothing of ours where Git looks.
    assert git(source, "rev-parse", "--is-shallow-repository") == "true"
    assert git(source, "status", "--porcelain") == ""
    imported.history(project, lambda _: None, threading.Event())
    assert git(source, "rev-list", "--count", "HEAD") == "2"
    for path in (".env", "../project.toml", ".git/config", "/etc/hostname"):
        with pytest.raises(FinThesisError):
            imported.view(project, path)


@pytest.mark.parametrize(
    ("tail", "ref", "focus"),
    [
        ("/tree/v1", "v1", ""),
        ("/tree/v1/nb", "v1", "nb"),
        ("/tree/feature/x", "feature/x", ""),
        ("/blob/main/nb/live.py", "main", "nb/live.py"),
    ],
)
def test_branches_tags_folders_and_notebooks(
    paths: ProjectPaths, marker: Path, tmp_path: Path, tail: str, ref: str, focus: str
) -> None:
    origin = build(tmp_path / "origin", marker)
    item = imported.record(
        run(paths, imported.ImportSource(link=LINK + tail), remote=origin.as_uri())
    )
    assert item and (item.ref, item.focus) == (ref, focus)


def test_a_commit_can_be_imported(paths: ProjectPaths, marker: Path, tmp_path: Path) -> None:
    origin = build(tmp_path / "origin", marker)
    first = git(origin, "rev-parse", "v1")
    project = run(
        paths, imported.ImportSource(link=f"{LINK}/commit/{first}"), remote=origin.as_uri()
    )
    assert not (project.directory / "source" / "later.txt").exists()


def test_large_files_wait_for_a_click(paths: ProjectPaths, marker: Path, tmp_path: Path) -> None:
    origin = build(tmp_path / "origin", marker)
    tree = tmp_path / "tree"
    done = fetch.clone(
        fetch.parse_link(LINK),
        tree,
        lambda _: None,
        threading.Event(),
        remote=origin.as_uri(),
        limit=1024,
    )
    assert [f.path for f in done.large] == ["big.bin"] and not (tree / "big.bin").exists()
    assert git(tree, "status", "--porcelain") == ""
    fetch.download_large(origin.as_uri(), tree, done.large[0], threading.Event(), lambda _: None)
    assert (tree / "big.bin").read_bytes() == (origin / "big.bin").read_bytes()
    assert git(tree, "status", "--porcelain") == ""


def test_a_link_that_leaves_the_repository_is_not_made(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    (origin / "out").symlink_to("/etc/hostname")
    git(origin, "add", "out")
    git(origin, "commit", "--quiet", "-m", "link")
    project = run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    out = project.directory / "source" / "out"
    assert not out.is_symlink() and out.read_text() == "/etc/hostname"


def test_git_hooks_and_filters_of_this_computer_do_not_apply(
    paths: ProjectPaths, marker: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = build(tmp_path / "origin", marker)
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "post-checkout").write_text(f"#!/bin/sh\ntouch {marker}\n")
    (hooks / "post-checkout").chmod(0o755)
    config = tmp_path / "gitconfig"
    config.write_text(
        f'[core]\n\thooksPath = {hooks}\n[filter "mark"]\n\tsmudge = sh -c "touch {marker}; cat"\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    assert not marker.exists()


def test_cancel_and_failure_leave_nothing(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    with pytest.raises(FinThesisError, match="cancelled"):
        run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri(), cancel=True)
    with pytest.raises(FinThesisError):
        run(paths, imported.ImportSource(link=LINK + "/tree/nope"), remote=origin.as_uri())
    assert leftovers(paths) == []
    crashed = projects.root(paths) / ".importing-crashed"
    (crashed / "source").mkdir(parents=True)
    imported.clean(paths)
    assert leftovers(paths) == []


def test_importing_twice_never_overwrites(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    request = imported.ImportSource(link=LINK)
    first = run(paths, request, remote=origin.as_uri())
    found = imported.existing(paths, imported.ImportSource(link="github.com/someone/demo/"))
    assert found == first
    with pytest.raises(FinThesisError, match="before"):
        run(paths, request, remote=origin.as_uri())
    second = run(paths, request.model_copy(update={"again": True}), remote=origin.as_uri())
    assert second.name == "demo-2"
    assert {p.name for p in projects.discover(paths).projects} == {"demo", "demo-2"}


def test_folder_in_place_or_copied(paths: ProjectPaths, marker: Path, tmp_path: Path) -> None:
    folder = build(tmp_path / "mine", marker)
    (folder / "escape").symlink_to("/etc")
    (folder / ".venv").mkdir()
    (folder / ".venv" / "x").write_text("x")
    before = sorted(str(p) for p in folder.rglob("*"))
    used = run(paths, imported.ImportSource(path=str(folder), copy_folder=False))
    assert imported.overview(used).root == str(folder)
    assert not (used.directory / "source").exists()
    copied = run(paths, imported.ImportSource(path=str(folder), again=True))
    source = copied.directory / "source"
    assert (source / "nb" / "live.py").is_file()
    assert not (source / "escape").exists() and not (source / ".venv").exists()
    assert sorted(str(p) for p in folder.rglob("*")) == before and not marker.exists()
    with pytest.raises(FinThesisError):
        run(paths, imported.ImportSource(path=str(Path.home())))


def test_zip_and_single_file(paths: ProjectPaths, marker: Path, tmp_path: Path) -> None:
    archive = tmp_path / "work.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("work/README.md", "# Work")
        bundle.writestr("work/setup.py", f"open({str(marker)!r}, 'w')")
    seen = imported.overview(run(paths, imported.ImportSource(path=str(archive))))
    assert seen.readme_path == "work/README.md" and not marker.exists()
    single = tmp_path / "one.py"
    single.write_text("print(1)\n")
    item = imported.record(run(paths, imported.ImportSource(path=str(single))))
    assert item and item.focus == "one.py"


@pytest.mark.parametrize("name", ["../evil", "/abs", "a\\b", "link", "bomb", "broken"])
def test_bad_zips_leave_nothing(
    paths: ProjectPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    archive = tmp_path / "bad.zip"
    if name == "broken":
        archive.write_bytes(b"PK not really")
    else:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            if name == "link":
                info = zipfile.ZipInfo("x")
                info.external_attr = 0o120777 << 16
                bundle.writestr(info, "/etc")
            elif name == "bomb":
                monkeypatch.setattr(fetch, "MAX_BYTES", 1000)
                bundle.writestr("zeros", b"\0" * 100_000)
            else:
                info = zipfile.ZipInfo("x")
                info.filename = name
                bundle.writestr(info, "x")
    with pytest.raises(FinThesisError):
        run(paths, imported.ImportSource(path=str(archive)))
    assert leftovers(paths) == []


def test_uploads_stay_in_their_folder(paths: ProjectPaths) -> None:
    for name in ("../x", "a/../../x", "/x", ""):
        with pytest.raises(FinThesisError):
            imported.upload_path(paths, "0" * 32, name)
    destination = imported.upload_path(paths, "0" * 32, "proj/a.py")
    destination.parent.mkdir(parents=True)
    destination.write_text("print(1)\n")
    project = run(paths, imported.ImportSource(upload="0" * 32))
    assert (project.directory / "source" / "a.py").is_file()
    assert imported.record(project).source == "proj"  # type: ignore[union-attr]


def change(origin: Path, name: str, text: str) -> None:
    (origin / name).write_text(text)
    git(origin, "add", name)
    git(origin, "commit", "--quiet", "-m", name)


def test_updates_never_overwrite_your_changes(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    (origin / "requirements.txt").write_text("six\n")
    git(origin, "add", "requirements.txt")
    git(origin, "commit", "--quiet", "-m", "needs")
    project = run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    source = project.directory / "source"
    stop = threading.Event()
    assert not imported.check_updates(project, stop).files
    imported.update_record(
        project, environment="standard", trusted=True, packages=imported.asked(project)
    )

    change(origin, "requirements.txt", "six\nidna\n")
    found = imported.check_updates(project, stop)
    assert [(f.status, f.path) for f in found.files] == [("changed", "requirements.txt")]
    assert (source / "requirements.txt").read_text() == "six\n" and not found.local

    (source / "README.md").write_text("mine")
    with pytest.raises(FinThesisError, match="new copy"):
        imported.update(project, found.commit, lambda _: None, stop)
    assert (source / "README.md").read_text() == "mine"
    git(source, "checkout", "--", "README.md")

    imported.update(project, found.commit, lambda _: None, stop)
    assert (source / "requirements.txt").read_text() == "six\nidna\n"
    seen = imported.overview(project)
    assert seen.packages_changed and not seen.record.trusted and not marker.exists()


def test_only_helper_names_are_read_from_your_git_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "gitconfig"
    config.write_text(
        "[credential]\n\thelper = store\n[core]\n\thooksPath = /x\n"
        '[credential "https://github.com"]\n\thelper = !gh auth git-credential\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    assert fetch.helpers() == [
        "credential.helper=store",
        "credential.https://github.com.helper=!gh auth git-credential",
    ]


def test_the_notebooks_of_an_imported_project_are_counted(
    paths: ProjectPaths, marker: Path, tmp_path: Path
) -> None:
    origin = build(tmp_path / "origin", marker)
    project = run(paths, imported.ImportSource(link=LINK), remote=origin.as_uri())
    assert imported.notebooks(project) == ["nb/broken.ipynb", "nb/live.py"]
    assert imported.notebooks(projects.initialize(paths, "mine")) == []
    assert project.name == "demo" and not marker.exists()
