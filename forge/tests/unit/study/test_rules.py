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


def uses(folder: Path, *rows: tuple[str, str, str, str]) -> Path:
    """One book, and a list for each (university, status, own author, found by)."""
    return study(
        folder,
        books=[{"book_id": "b"}],
        lists=[
            {"list_id": str(index), "university": row[0], "status": row[1]}
            for index, row in enumerate(rows)
        ],
        uses=[
            {"book_id": "b", "list_id": str(index), "own_author": row[2], "found_by": row[3]}
            for index, row in enumerate(rows)
        ],
    )


A = ("A", "read", "no", "topic")
B = ("B", "read", "no", "topic")


def test_three_universities_are_needed(tmp_path: Path) -> None:
    folder = uses(tmp_path, A, B, ("C", "read", "no", "topic"))
    assert rules.passing(folder) == {"b"}
    assert rules.passing(folder, needed=4) == set()


def test_a_course_by_the_author_does_not_count(tmp_path: Path) -> None:
    assert rules.passing(uses(tmp_path, A, B, ("C", "read", "yes", "topic"))) == set()


def test_two_courses_at_one_university_count_once(tmp_path: Path) -> None:
    assert rules.universities(uses(tmp_path, A, A, B))["b"] == {"A", "B"}


def test_a_list_that_was_not_read_does_not_count(tmp_path: Path) -> None:
    assert rules.passing(uses(tmp_path, A, B, ("C", "gone", "no", "topic"))) == set()


def test_only_lists_found_by_topic_count(tmp_path: Path) -> None:
    for found in ("title", "not recorded"):
        folder = uses(tmp_path, A, B, ("C", "read", "no", found))
        assert rules.passing(folder) == set()
        assert rules.passing(folder, fair=False) == {"b"}


def test_sources_of_a_person(tmp_path: Path) -> None:
    award = {"person_id": "p", "giver": "Risk.net", "status": "confirmed", "source_kind": "giver"}
    folder = study(
        tmp_path,
        people=[{"person_id": "p", "book_id": "b"}],
        awards=[award, award, {**award, "giver": "Own", "source_kind": "winner's own page"}],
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
        assert use["found_by"] in ("topic", "title", "not recorded")
    assert {row["person_id"] for row in rules.read(folder, "awards")} <= people
    assert {row["person_id"] for row in rules.read(folder, "papers")} <= people
