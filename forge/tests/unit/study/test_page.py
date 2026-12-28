"""The page, the study notebook and the CSV files must say the same."""

import json
import socket
from pathlib import Path
from typing import Any

import matplotlib
import pytest

from forge.study import page, rules

matplotlib.use("Agg")


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("Study tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.mark.filterwarnings("ignore:FigureCanvasAgg")
def test_the_page_matches_the_study_notebook(monkeypatch: pytest.MonkeyPatch) -> None:
    folder = rules.latest()
    monkeypatch.chdir(folder)
    run: dict[str, Any] = {}
    for cell in json.loads((folder / "study.ipynb").read_text())["cells"]:
        if cell["cell_type"] == "code":
            exec("".join(cell["source"]), run)
    shown = page.page()
    books = {book.id for book in shown.books}
    assert books == set(run["on_page"])
    assert {book.id for book in shown.books if not book.pick} == set(run["passed"])
    for book in shown.books:
        assert book.universities == run["counts"][book.id][1]
        assert len({course.university for course in book.courses}) == book.universities
    on = {p["person_id"] for p in run["people"] if p["on_page"] == "yes"}
    assert {person.id for person in shown.people} == on
    for person in shown.people:
        assert person.sources == run["named"][person.id]
        assert bool(person.pick) == (person.sources < 2)


def test_nothing_unchecked_is_shown() -> None:
    folder = rules.latest()
    lists = rules.read(folder, "lists")
    unread = {row["url"] for row in lists if row["status"] != "read"}
    shown = page.page()
    assert not unread & {course.url for book in shown.books for course in book.courses}
    assert all(award.url.startswith("https://") for p in shown.people for award in p.awards)


def test_the_readme_says_what_the_page_says() -> None:
    shown = page.page()
    text = (rules.latest() / "README.md").read_text(encoding="utf-8")
    assert f"{shown.lists} course lists recorded, {shown.lists_read} read" in text
    assert f"{shown.universities} universities in {shown.countries} countries" in text
    books = sum(not book.pick for book in shown.books)
    people = sum(not person.pick for person in shown.people)
    assert f"| Pass the rules | {books} | {people} |" in text
    assert f"| Our picks | {len(shown.books) - books} | {len(shown.people) - people} |" in text


def test_the_words_cover_exactly_the_entries_on_the_page(tmp_path: Path) -> None:
    folder = rules.latest()
    shown = page.page()
    for name, entries in (("books", shown.books), ("people", shown.people)):
        key = "book_id" if name == "books" else "person_id"
        on = {row[key] for row in rules.read(folder, name) if row["on_page"] == "yes"}
        assert {entry.id for entry in entries} == on
