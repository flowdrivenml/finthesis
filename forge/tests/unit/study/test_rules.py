import csv
from pathlib import Path

from forge.study import rules


def study(folder: Path, **tables: list[dict[str, str]]) -> Path:
    for name, rows in tables.items():
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return folder


def uses(folder: Path, *rows: tuple[str, str, str]) -> Path:
    """One book, and a list for each (university, status, own author)."""
    return study(
        folder,
        books=[{"book_id": "b"}],
        lists=[
            {"list_id": str(index), "university": university, "status": status}
            for index, (university, status, _) in enumerate(rows)
        ],
        uses=[
            {"book_id": "b", "list_id": str(index), "own_author": own}
            for index, (_, _, own) in enumerate(rows)
        ],
    )


def test_three_universities_are_needed(tmp_path: Path) -> None:
    folder = uses(tmp_path, ("A", "read", "no"), ("B", "read", "no"), ("C", "read", "no"))
    assert rules.books(folder) == {"b"}
    assert rules.books(folder, needed=4) == set()


def test_a_course_by_the_author_does_not_count(tmp_path: Path) -> None:
    folder = uses(tmp_path, ("A", "read", "no"), ("B", "read", "no"), ("C", "read", "yes"))
    assert rules.books(folder) == set()


def test_two_courses_at_one_university_count_once(tmp_path: Path) -> None:
    folder = uses(tmp_path, ("A", "read", "no"), ("A", "read", "no"), ("B", "read", "no"))
    assert rules.universities(folder)["b"] == ["A", "B"]


def test_a_list_that_was_not_read_does_not_count(tmp_path: Path) -> None:
    folder = uses(tmp_path, ("A", "read", "no"), ("B", "read", "no"), ("C", "gone", "no"))
    assert rules.books(folder) == set()


def test_one_giver_counts_once_and_a_listed_book_counts_once(tmp_path: Path) -> None:
    award = {"person_id": "p", "award": "x", "giver": "Risk.net", "status": "confirmed"}
    folder = study(
        tmp_path,
        people=[{"person_id": "p", "book_id": "b"}],
        awards=[{**award, "year": "2001"}, {**award, "year": "2002"}],
    )
    assert rules.people(folder, set())["p"].sources == 1
    assert rules.people(folder, {"b"})["p"].sources == 2


def test_the_saved_study_holds_together() -> None:
    folder = rules.latest()
    lists = {row["list_id"] for row in rules.read(folder, "lists")}
    books = {row["book_id"] for row in rules.read(folder, "books")}
    people = {row["person_id"] for row in rules.read(folder, "people")}
    for use in rules.read(folder, "uses"):
        assert use["list_id"] in lists and use["book_id"] in books
    assert {row["person_id"] for row in rules.read(folder, "awards")} <= people
    assert {row["person_id"] for row in rules.read(folder, "papers")} <= people
