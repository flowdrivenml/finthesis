"""Apply the counting rules to one dated study.

A study is a folder of CSV files. Everything here is worked out from those files,
so anyone can repeat it without a network.
"""

from __future__ import annotations

import csv
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

UNIVERSITIES_NEEDED = 3
SOURCES_NEEDED = 2
STUDIES = Path(__file__).parent


def latest() -> Path:
    """The newest dated study. Older ones stay beside it."""
    return max(STUDIES.glob("????-??-??"))


def read(folder: Path, name: str) -> list[dict[str, str]]:
    with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@dataclass(frozen=True)
class Person:
    awards: tuple[str, ...]
    books: tuple[str, ...]
    givers: tuple[str, ...]

    @property
    def sources(self) -> int:
        """Each giver of awards counts once; a book on the list counts once."""
        return len(self.givers) + bool(self.books)


def universities(folder: Path, *, only: Collection[str] | None = None) -> dict[str, list[str]]:
    """The universities that use each book, without its authors' own courses.

    ``only`` limits the count to those list ids.
    """
    lists = {row["list_id"]: row for row in read(folder, "lists")}
    found: dict[str, set[str]] = {row["book_id"]: set() for row in read(folder, "books")}
    for use in read(folder, "uses"):
        source = lists[use["list_id"]]
        if only is not None and use["list_id"] not in only:
            continue
        if use["own_author"] == "no" and source["status"] == "read":
            found[use["book_id"]].add(source["university"])
    return {book: sorted(names) for book, names in found.items()}


def books(
    folder: Path, *, needed: int = UNIVERSITIES_NEEDED, only: Collection[str] | None = None
) -> set[str]:
    return {book for book, names in universities(folder, only=only).items() if len(names) >= needed}


def people(folder: Path, listed_books: Collection[str]) -> dict[str, Person]:
    """What supports each person, given the books that are on the list."""
    awards = [row for row in read(folder, "awards") if row["status"] == "confirmed"]
    result = {}
    for row in read(folder, "people"):
        mine = [award for award in awards if award["person_id"] == row["person_id"]]
        result[row["person_id"]] = Person(
            awards=tuple(f"{award['award']} {award['year']}" for award in mine),
            books=(row["book_id"],) if row["book_id"] in listed_books else (),
            givers=tuple(sorted({award["giver"] for award in mine})),
        )
    return result
