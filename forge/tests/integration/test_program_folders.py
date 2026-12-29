"""Program folders: what is found and offered. Nothing is built or run here."""

from pathlib import Path

import pytest

from forge.lab import projects
from forge.lab.programs import manifest, starters
from forge.startup.context import ApplicationContext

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


@pytest.mark.parametrize("name", ["aaa", "serde_json-like", "zzz", "Ünïcode", "2nd try", "мой код"])
def test_the_lock_file_keeps_cargos_order(name: str) -> None:
    package = starters.package_name(starters.folder_name(name))
    assert package.isascii() and package[0].isalpha()
    text = starters.lock_file(package)
    names = [line.split('"')[1] for line in text.splitlines() if line.startswith("name = ")]
    assert names == sorted(names) and package in names and len(names) == 106


def test_programs_already_there_are_offered_and_left_alone(
    context: ApplicationContext, bars: Path, project: projects.Project
) -> None:
    folder = project.directory / "tools" / "speed"
    (folder / "src").mkdir(parents=True)
    (folder / "Cargo.toml").write_text('[package]\nname = "speed"\nversion = "0.1.0"\n')
    (folder / "src/main.rs").write_text("fn main() {}\n")
    found, offers = manifest.discover(project)
    assert found == [] and [(o.id, o.language) for o in offers] == [("tools/speed", "rust")]
    assert not (folder / manifest.FILE).exists()
    starters.adopt(project, offers[0], {"bars": BARS})
    item = manifest.find(project, "tools/speed").manifest
    assert item and item.run == ["target/release/speed"] and "--locked" not in item.build
    assert (folder / "src/main.rs").read_text() == "fn main() {}\n"
