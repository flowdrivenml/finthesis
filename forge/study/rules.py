"""The rules of the study, applied to the dated CSV files.

A book is listed when at least three universities use it, counting only course
lists that were found by searching for a topic. A person is listed when at least
two independent sources name them. Whatever falls short, and is still shown, is
marked as our own pick.
"""

import csv
from dataclasses import dataclass
from pathlib import Path

UNIVERSITIES_NEEDED = 3
SOURCES_NEEDED = 2
STUDIES = Path(__file__).parent


def latest(root: Path = STUDIES) -> Path:
    """The newest dated study. An older one stays beside it."""
    return max(path for path in root.glob("????-??-??") if path.is_dir())


def read(folder: Path, name: str) -> list[dict[str, str]]:
    with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def universities(folder: Path, *, fair: bool = True) -> dict[str, set[str]]:
    """For each book, the universities that count. `fair=False` counts every list read."""
    lists = {row["list_id"]: row for row in read(folder, "lists")}
    found: dict[str, set[str]] = {row["book_id"]: set() for row in read(folder, "books")}
    for use in read(folder, "uses"):
        course = lists[use["list_id"]]
        if use["own_author"] != "no" or course["status"] != "read":
            continue
        if fair and use["found_by"] != "topic":
            continue
        found[use["book_id"]].add(course["university"])
    return found


def passing(folder: Path, needed: int = UNIVERSITIES_NEEDED, *, fair: bool = True) -> set[str]:
    return {book for book, names in universities(folder, fair=fair).items() if len(names) >= needed}


@dataclass(frozen=True)
class Person:
    awards: list[dict[str, str]]
    # A listed book counts once, however many there are.
    book: str | None
    sources: int


def people(folder: Path, listed_books: set[str]) -> dict[str, Person]:
    awards = read(folder, "awards")
    found: dict[str, Person] = {}
    for row in read(folder, "people"):
        mine = [
            award
            for award in awards
            if award["person_id"] == row["person_id"]
            and award["status"] == "confirmed"
            and award["source_kind"] != "winner's own page"
        ]
        book = row["book_id"] if row["book_id"] in listed_books else None
        sources = len({award["giver"] for award in mine}) + bool(book)
        found[row["person_id"]] = Person(mine, book, sources)
    return found
