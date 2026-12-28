"""Which data may go when a project goes. Each condition alone must keep it."""

from pathlib import Path

import pytest

from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import projects
from forge.shared.paths import ProjectPaths

from .test_engine import SPOT, Binance, get, no_waiting, workspace

__all__ = ["no_waiting"]
NAME = SPOT.dataset("trades")


def made(tmp_path: Path) -> tuple[ProjectPaths, Store, Path, projects.Project, projects.Project]:
    """Two projects; data fetched for the first."""
    data, root = workspace(tmp_path)
    paths = ProjectPaths(tmp_path, root)
    mine = projects.initialize(paths, "mine")
    other = projects.initialize(paths, "other")
    get(Binance([1]), data, root, 1, 1, keep=False)
    use.record(data, mine, NAME)
    return paths, data, root, mine, other


def offered(paths: ProjectPaths, data: Store, project: projects.Project) -> list[str]:
    return [item.name for item in use.offered(paths, data, project, set())]


def test_data_only_this_project_uses_is_offered_and_deleted(tmp_path: Path) -> None:
    paths, data, root, mine, _ = made(tmp_path)
    (item,) = use.offered(paths, data, mine, set())
    assert item.name == NAME and item.bytes > 0
    dataset = data.load(NAME, "raw")
    file = data.location(dataset, dataset.latest.files[0])
    assert data.delete(NAME, "raw", root) == item.bytes
    assert not file.exists() and not data.entries()
    # And it can be fetched again.
    assert get(Binance([1]), data, root, 1, 1).done == 1


def test_data_to_keep_is_not_offered(tmp_path: Path) -> None:
    paths, data, _, mine, _ = made(tmp_path)
    data.mark(NAME, "raw", keep=True)
    assert offered(paths, data, mine) == []


def test_data_without_a_note_is_kept(tmp_path: Path) -> None:
    """Everything that existed before, and the user's own files."""
    data, root = workspace(tmp_path)
    paths = ProjectPaths(tmp_path, root)
    mine = projects.initialize(paths, "mine")
    get(Binance([1]), data, root, 1, 1)
    use.record(data, mine, NAME)
    assert offered(paths, data, mine) == []


def test_data_another_project_lists_is_kept(tmp_path: Path) -> None:
    paths, data, root, mine, other = made(tmp_path)
    use.record(data, other, NAME)
    assert offered(paths, data, mine) == []
    # Stored once for both.
    assert len(list(root.rglob("*.zip"))) == 1


@pytest.mark.parametrize("file", ["notebooks/a.py", "notebooks/a.ipynb", "settings.toml"])
def test_data_named_in_other_code_is_kept(tmp_path: Path, file: str) -> None:
    paths, data, _, mine, other = made(tmp_path)
    path = other.directory / file
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'data("{NAME}", kind="raw")')
    assert offered(paths, data, mine) == []


def test_files_outside_the_data_folder_are_kept(tmp_path: Path) -> None:
    paths, data, _, mine, _ = made(tmp_path)
    elsewhere = ProjectPaths(paths.root, paths.data_root / "nothing is here")
    assert use.offered(elsewhere, data, mine, set()) == []


def test_data_in_use_or_unclear_is_kept(tmp_path: Path) -> None:
    paths, data, _, mine, other = made(tmp_path)
    assert use.offered(paths, data, mine, {NAME}) == []
    assert use.offered(paths, data, mine, None) == []
    (other.directory / "project.toml").write_text("broken")
    assert offered(paths, data, mine) == []


def test_new_days_and_a_rebuild_keep_what_is_noted(tmp_path: Path) -> None:
    paths, data, root, mine, _ = made(tmp_path)
    get(Binance([1, 2]), data, root, 1, 2)
    data.rebuild()
    extra = data.load(NAME, "raw").model_extra
    assert not use.keeps(extra) and use.recorded(extra) == [{"id": mine.id, "name": "mine"}]
    assert use.listed(mine) == [NAME]
    assert offered(paths, data, mine) == [NAME]
