"""Research upgrades must preflight the complete legacy inventory."""

import fcntl
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from forge.lab import projects
from forge.lab.projects.migration import migrate
from forge.lab.tracking import files
from forge.shared.errors import FinThesisError
from forge.shared.ownership import acquire_file_lock
from forge.shared.paths import ProjectPaths


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ProjectPaths:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return ProjectPaths(tmp_path, tmp_path / "data")


def _project(path: Path, name: str = "liquidity", identity: str | None = None) -> str:
    path.mkdir(parents=True)
    identity = identity or str(uuid4())
    (path / "project.toml").write_text(projects.descriptor(projects.Project(identity, name, path)))
    return identity


def test_private_research(paths: ProjectPaths) -> None:
    root = paths.root
    before = root / "workspace"
    project = before / "research/liquidity"
    identity = _project(project)
    note = project / "notebooks" / "analysis.py"
    note.parent.mkdir()
    note.write_text("raise RuntimeError('never run')")
    stat_before = note.stat()
    (project / "alias").symlink_to("notebooks/analysis.py")
    (project / ".env").write_bytes(b"private")
    (project / "templates").mkdir()
    (project / "templates/personal.ipynb").write_bytes(b"project")
    (project.parent / ".notes").write_bytes(b"hidden")
    for category in ("notebooks", "projects"):
        folder = before / "templates/research" / category / "my-template"
        folder.mkdir(parents=True)
        (folder / "template.toml").write_text(
            f'[template]\nname="local"\nversion="1.0.0"\ncategory="research/{category}"\n'
        )
    other = projects.initialize(paths, "unrelated")
    plan = migrate(root, dry_run=True)
    assert note.exists() and len(plan) == 4
    assert migrate(root) == plan
    assert not before.exists() and not migrate(root)
    assert projects.resolve(paths, "unrelated") == other
    new = projects.resolve(paths, identity)
    assert new.directory == root / "research/liquidity"
    assert (new.directory / "alias").stat().st_ino == stat_before.st_ino
    assert (new.directory / ".env").read_bytes() == b"private"
    assert (new.directory / "templates/personal.ipynb").read_bytes() == b"project"
    assert (new.directory.parent / ".notes").read_bytes() == b"hidden"
    for category in ("notebooks", "projects"):
        assert (root / "research/templates" / category / "my-template/template.toml").exists()
    assert not projects.discover(paths).issues


def test_research_reserved(paths: ProjectPaths) -> None:
    migrate(paths.root)
    for name in ("templates", "Templates"):
        with pytest.raises(FinThesisError, match="reserved"):
            projects.initialize(paths, name)
    (paths.root / "research/templates/project.toml").write_text("private")
    assert projects.discover(paths) == projects.Inventory((), ())
    with pytest.raises(FinThesisError, match="Relocate"):
        migrate(paths.root)


@pytest.mark.parametrize("conflict", ["name", "UUID", "directory", "template"])
def test_preflight_all_collisions(paths: ProjectPaths, conflict: str) -> None:
    old = paths.root / "workspace/research"
    _project(old / "first", "first")
    identity = _project(old / "second")
    existing = paths.root / "research"
    if conflict == "name":
        _project(existing / "alias")
    elif conflict == "UUID":
        _project(existing / "alias", "another", identity)
    elif conflict == "directory":
        (existing / "second").mkdir(parents=True)
    else:
        original = old.parent / "templates/research/notebooks"
        original.mkdir(parents=True)
        (original / "sample.ipynb").write_bytes(b"personal")
        dest = existing / "templates/notebooks/alias"
        dest.mkdir(parents=True)
        (dest / "template.toml").write_text(
            '[template]\nname="sample"\nversion="1.0.0"\ncategory="research/notebooks"\n'
        )
    with pytest.raises(FinThesisError, match="Duplicate|conflict"):
        migrate(paths.root)
    assert (old / "first").exists() and (old / "second").exists()
    assert not (existing / "first").exists()


@pytest.mark.parametrize("location", ["owner", "editor", "linked", "target", "external"])
def test_refuse_active_or_unsafe(paths: ProjectPaths, location: str) -> None:
    root = paths.root
    old = root / "workspace/research/liquidity"
    _project(old)
    if location in {"owner", "editor"}:
        lock = (
            root / ".finthesis.lock"
            if location == "owner"
            else Path.home() / ".local/share/finthesis/lab/key/marimo/note/server.lock"
        )
        with acquire_file_lock(lock), pytest.raises(FinThesisError):
            migrate(root)
    else:
        external = root / "external"
        external.mkdir()
        if location == "target":
            (root / "research").symlink_to(external)
        elif location == "linked":
            (old.parent / "linked").symlink_to(external)
        else:
            (old / "link").symlink_to("../../../external")
        with pytest.raises(FinThesisError):
            migrate(root)
        assert not list(external.iterdir())
    assert old.exists()


def test_exclusive_move_and_interrupted_upgrade(paths: ProjectPaths) -> None:
    root = paths.root
    old = root / "workspace/research"
    first = _project(old / "first", "first")
    second = _project(old / "second", "second")
    original = files.move_exclusive

    def compete(src: int, name: str, dest: int, final: str) -> None:
        if name == "second":
            (root / "research/second").mkdir()
        original(src, name, dest, final)

    with patch.object(files, "move_exclusive", compete), pytest.raises(FinThesisError):
        migrate(root)
    assert projects.resolve(paths, "first").id == first
    assert (old / "second/project.toml").exists()
    (root / "research/second").rmdir()
    (old.parent / "unmanaged").write_text("local")
    assert len(migrate(root)) == 1
    assert projects.resolve(paths, "second").id == second
    assert not migrate(root)
    assert (old.parent / "unmanaged").read_text() == "local"


def test_block_active_local_study(paths: ProjectPaths) -> None:
    old = paths.root / "workspace/research/work"
    identity = _project(old)
    study = paths.root / "workspace/experiments" / identity / "studies" / str(uuid4())
    study.mkdir(parents=True)
    fd = os.open(study, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        with pytest.raises(FinThesisError, match="active study"):
            migrate(paths.root)
        assert old.exists()
    finally:
        os.close(fd)
    assert len(migrate(paths.root)) == 2
