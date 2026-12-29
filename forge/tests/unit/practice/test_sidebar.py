"""A sidebar saved before Practice existed is given it once, and nothing else moves."""

from __future__ import annotations

from forge.studio.layout import Layout, SidebarSection, offer

SEEN = {"data-sources", "my-data", "instruments", "study"}


def test_a_saved_sidebar_gets_practice_once_beside_study() -> None:
    saved = Layout(sections=[SidebarSection(id="mine", name="Mine", tools=["study", "news"])])
    assert offer(saved, SEEN).sections == [
        SidebarSection(id="mine", name="Mine", tools=["study", "practice", "news"])
    ]
    assert offer(saved, SEEN | {"practice"}) == saved
    assert saved.sections is not None and saved.sections[0].tools == ["study", "news"]
