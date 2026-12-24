"""Suggestions state only what was found."""

from pathlib import Path

import httpx
import pytest

from forge.lab import projects
from forge.shared.paths import ProjectPaths
from forge.studio.apps import suggestions
from forge.studio.apps.routes import Apps

from .fakes import Machine

pytestmark = pytest.mark.integration


def make(workspace: Path, name: str = "one") -> projects.Project:
    return projects.initialize(ProjectPaths.resolve(root=workspace), name)


def signals(workspace: Path, project: projects.Project) -> suggestions.Signals:
    return suggestions.scan(ProjectPaths.resolve(root=workspace), project)


def names(found: suggestions.Signals, *, gpu: bool = False) -> list[str]:
    return [item.tool for item in suggestions.rules(found, gpu=gpu)]


def test_an_empty_project_has_none(workspace: Path) -> None:
    project = make(workspace)
    (project.directory / "notes.md").write_text("import torch\n")
    assert names(signals(workspace, project), gpu=True) == []


def test_each_rule_and_its_reason(workspace: Path) -> None:
    learning = make(workspace, "learning")
    (learning.directory / "model.py").write_text("import torch\nfrom sklearn import svm\n")
    found = suggestions.rules(signals(workspace, learning), gpu=True)
    assert [i.tool for i in found] == ["mlflow", "tensorboard", "nvtop"]
    assert found[0].reason == "This project uses PyTorch and scikit-learn."
    assert names(signals(workspace, learning)) == ["mlflow", "tensorboard"]

    data = make(workspace, "data")
    with (data.directory / "ticks.parquet").open("wb") as stream:
        stream.truncate(suggestions.LARGE + 5)
    (data.directory / "small.parquet").write_bytes(b"PAR1")
    (only,) = suggestions.rules(signals(workspace, data), gpu=True)
    assert only.tool == "duckdb" and only.reason == "This project has a Parquet file of 100 MB."

    rust = make(workspace, "rust")
    (rust.directory / "Cargo.toml").write_text("[package]\n")
    assert names(signals(workspace, rust)) == ["perf", "hotspot"]

    chip = make(workspace, "chip")
    (chip.directory / "proof.v").write_text("Theorem t : True.\n")
    assert names(signals(workspace, chip)) == []
    (chip.directory / "top.v").write_text("module top;\nendmodule\n")
    assert names(signals(workspace, chip)) == ["verilator", "gtkwave"]


def test_the_scan_is_bounded(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = make(workspace)
    hidden = project.directory / ".venv/lib"
    hidden.mkdir(parents=True)
    (hidden / "x.py").write_text("import torch\n")
    assert not signals(workspace, project).libraries
    for number in range(10):
        (project.directory / f"a{number}.txt").touch()
    (project.directory / "z.py").write_text("import torch\n")
    monkeypatch.setattr(suggestions, "FILES", 5)
    assert not signals(workspace, project).libraries


def test_graphics_card(tmp_path: Path) -> None:
    vendor = tmp_path / "card0/device/vendor"
    vendor.parent.mkdir(parents=True)
    vendor.write_text("0x8086\n")
    assert not suggestions.graphics_card(tmp_path)
    vendor.write_text("0x10de\n")
    assert suggestions.graphics_card(tmp_path)


@pytest.mark.anyio
async def test_installed_and_hidden_are_not_suggested(
    machine: Machine, apps: Apps, client: httpx.AsyncClient, workspace: Path
) -> None:
    project = make(workspace)
    (project.directory / "lib.rs").write_text("")
    (project.directory / "top.sv").write_text("module top; endmodule\n")

    async def suggested() -> list[str]:
        reply = await client.get(f"/apps/suggestions/{project.id}")
        return [item["id"] for item in reply.json()]

    assert await suggested() == ["perf", "hotspot", "verilator"]
    machine.program("perf")
    await client.post("/apps/refresh")
    assert await suggested() == ["hotspot", "verilator", "gtkwave"]
    (await client.post("/apps/suggestions/hide", json={"tool": "hotspot"})).raise_for_status()
    assert await suggested() == ["verilator", "gtkwave"]
    # The choice is kept after Studio restarts.
    assert Apps(apps.context).hidden().hidden == ["hotspot"]
