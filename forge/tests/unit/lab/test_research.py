"""One project and one bounded input, using real local MarketData predicates."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from docs.content.examples.notebooks.dataset_fixtures import ID_BASE, NAMESPACE

from forge.cli.main import main
from forge.lab import Research, StreamRequest, projects
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

TRADE = StreamRequest(
    stream_id="binance.linear.perpetual.ETHUSDT.trades",
    kind="trades",
    instrument_id=ID_BASE,
    instrument_namespace=NAMESPACE,
)
PUB = Path("example/datasets/merged/501")


@pytest.fixture
def workspace(tmp_path: Path) -> ProjectPaths:
    (tmp_path / "engine").mkdir()
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    paths = ProjectPaths.resolve(root=tmp_path, data_root=Path("example"))
    projects.initialize(paths, "liquidity")
    return paths


def test_local_project(
    workspace: ProjectPaths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = workspace.root
    monkeypatch.delenv("FINTHESIS_PROJECT_ROOT", raising=False)
    assert main(["--project-root", str(root), "--json", "research", "show", "liquidity"]) == 0
    identity = json.loads(capsys.readouterr().out)["project"]["id"]
    note = projects.notebook(workspace, identity, "draft")
    (note.parent / "link.ipynb").symlink_to(note)
    p = Research.open(identity, root=root, data_root=Path("example"))
    assert p.notebook is p.notebook_metadata is None
    assert p.project == Research.discover(root=root).projects[0]
    assert p.configuration["project"]["id"] == p.project.id == identity
    assert p.experiments == root / "research/.experiments" / identity
    assert not p.experiments.parent.exists()
    moved = p.directory.rename(p.directory.with_name("relocated"))
    for cwd in (root, moved, moved / "notebooks"):
        monkeypatch.chdir(cwd)
        current = Research.open("liquidity", notebook="draft.ipynb")
        assert current.notebook == moved / "notebooks/draft.ipynb"
        assert (
            current.notebook_metadata
            and current.notebook_metadata["kernelspec"]["name"] == "finthesis-research"
        )
        assert current.experiments == p.experiments
    for name in ("../project.toml", "link.ipynb", "absent.ipynb"):
        with pytest.raises(ValueError):
            Research.open(identity, notebook=name)
    shutil.copytree(moved, moved.with_name("copy"), symlinks=True)
    with pytest.raises(FinThesisError, match="Duplicate"):
        Research.open("liquidity")


def test_without_extras(workspace: ProjectPaths) -> None:
    code = """
import sys
from forge.lab import Research
assert Research.open('liquidity').project.name == 'liquidity'
assert not {'pyarrow','polars','optuna','jupyterlab','forge.lab.tracking'} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", code], cwd=workspace.root, check=True, timeout=10)














