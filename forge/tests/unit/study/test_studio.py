import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from forge.studio import study
from forge.studio.layout import Layout, SidebarSection, offer


def test_get_data_opens_with_the_choices_filled() -> None:
    today = datetime(2026, 12, 28, tzinfo=UTC)
    assert study.get_data_link("trades", today) == (
        "/get-data?i=BTC%7CUSDT%7Cspot%7C%7C&to=2026-12-27&kind=trades&from=2026-12-27"
    )
    assert "kind=bars&every=1d&from=2023-12-28" in study.get_data_link("bars-1d", today)


def test_a_saved_sidebar_gets_study_once_beside_papers() -> None:
    saved = Layout(sections=[SidebarSection(id="mine", name="Mine", tools=["papers", "news"])])
    seen = {"data-sources", "my-data", "instruments"}
    assert offer(saved, seen).sections == [
        SidebarSection(id="mine", name="Mine", tools=["papers", "study", "practice", "news"])
    ]
    assert offer(saved, seen | {"study", "practice"}) == saved
    assert saved.sections is not None and saved.sections[0].tools == ["papers", "news"]


def test_the_copy_of_the_study_runs_on_its_own_and_replaces_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    (project / "notebooks").mkdir(parents=True)

    def publish(paths: object, selector: str, base: str, suffix: str, text: str) -> Path:
        path = project / "notebooks" / (base + suffix)
        path.write_text(text, encoding="utf-8")
        return path

    monkeypatch.setattr(study.notebooks, "publish", publish)
    mine = project / "notebooks" / "study-2026-12-28-data"
    mine.mkdir()
    (mine / "mine.csv").write_text("kept")
    name = study._full_study(SimpleNamespace(paths=None), "p")  # pyright: ignore
    data = project / "notebooks" / "study-2026-12-28-data-2"
    assert (mine / "mine.csv").read_text() == "kept" and (data / "lists.csv").is_file()
    cells = json.loads((project / "notebooks" / name).read_text())["cells"]
    assert any(f"DATA = Path('{data.name}')" in "".join(c["source"]) for c in cells)


def test_notes_are_private_and_can_be_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def folder(context: object) -> Path:
        return tmp_path

    monkeypatch.setattr(study, "shared_directory", folder)
    change = study.StudyNoteChange(id="hull", note="chapter 2", status="later")
    study._write_note(None, change)  # pyright: ignore
    assert study._notes(None).entries["hull"].note == "chapter 2"  # pyright: ignore
    study._write_note(None, study.StudyNoteChange(id="hull"))  # pyright: ignore
    assert study._notes(None).entries == {}  # pyright: ignore
