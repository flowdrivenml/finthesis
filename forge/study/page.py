"""What the Study page shows: our words from study.toml, the facts from the CSVs."""

import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from . import rules

BOOK_PICK = "We find it useful. It does not reach three universities in our fair count."
PERSON_PICK = "We find their work useful. It does not reach two sources in our fair count."


class StudyCourse(BaseModel):
    university: str
    course: str
    year: str
    url: str
    # Empty when it counts.
    why_not: str = ""


class StudyAward(BaseModel):
    award: str
    year: str
    giver: str
    url: str
    source_kind: str
    note: str


class StudyPaper(BaseModel):
    title: str
    authors: list[str]
    year: str
    doi: str
    url: str
    # The paper's identity in Papers, when it is already there.
    local: str = ""


class StudyBook(BaseModel):
    id: str
    title: str
    authors: list[str]
    year: int
    topic: str
    level: str
    start_here: bool
    pick: str
    learn: str
    mind: str
    universities: int
    courses: list[StudyCourse]
    not_counted: list[StudyCourse]
    repository: str
    notebook: str


class StudyPerson(BaseModel):
    id: str
    name: str
    topic: str
    known_for: str
    learn: str
    mind: str
    pick: str
    sources: int
    awards: list[StudyAward]
    book: str
    papers: list[StudyPaper]
    notebook: str


class StudyPage(BaseModel):
    study: str
    lists: int
    lists_read: int
    universities: int
    countries: int
    books: list[StudyBook]
    people: list[StudyPerson]


def _why_not(use: dict[str, str], status: str) -> str:
    if use["own_author"] != "no":
        return "Taught by an author of the book"
    if status != "read":
        return "The list could not be checked"
    if use["found_by"] == "title":
        return "Found by searching for the book's title"
    if use["found_by"] != "topic":
        return "How it was found was not recorded"
    return ""


def page(root: Path = rules.STUDIES) -> StudyPage:
    words: dict[str, Any] = tomllib.loads((root / "study.toml").read_text(encoding="utf-8"))
    folder = root / str(words["study"])
    lists = {row["list_id"]: row for row in rules.read(folder, "lists")}
    uses = rules.read(folder, "uses")
    books = {row["book_id"]: row for row in rules.read(folder, "books")}
    counted = rules.universities(folder)
    passing = rules.passing(folder)

    def courses(book: str, counts: bool) -> list[StudyCourse]:
        found: list[StudyCourse] = []
        for use in uses:
            if use["book_id"] != book:
                continue
            course = lists[use["list_id"]]
            why = _why_not(use, course["status"])
            if (why == "") == counts:
                found.append(
                    StudyCourse(
                        university=course["university"],
                        course=course["course"],
                        year=course["year"],
                        url=course["url"],
                        why_not=why,
                    )
                )
        return sorted(found, key=lambda item: (item.university, item.course))

    shown: list[StudyBook] = []
    for entry in words["book"]:
        row = books[entry["id"]]
        shown.append(
            StudyBook(
                id=entry["id"],
                title=row["title"],
                authors=row["authors"].split("; "),
                year=entry["year"],
                topic=entry["topic"],
                level=entry["level"],
                start_here=entry.get("start_here", False),
                pick="" if entry["id"] in passing else BOOK_PICK,
                learn=entry["learn"],
                mind=entry["mind"],
                universities=len(counted[entry["id"]]),
                courses=courses(entry["id"], True),
                not_counted=courses(entry["id"], False),
                repository=entry.get("repository", ""),
                notebook=entry.get("notebook", ""),
            )
        )

    listed = {book.id for book in shown if not book.pick}
    found = rules.people(folder, listed)
    rows = {row["person_id"]: row for row in rules.read(folder, "people")}
    papers = rules.read(folder, "papers")
    people: list[StudyPerson] = []
    for entry in words["person"]:
        identity = entry["id"]
        row, person = rows[identity], found[identity]
        named = person.sources >= rules.SOURCES_NEEDED
        people.append(
            StudyPerson(
                id=identity,
                name=row["name"],
                topic=entry["topic"],
                known_for=entry["known_for"],
                learn=entry["learn"],
                mind=entry["mind"],
                pick="" if named else row["pick_reason_opinion"] or PERSON_PICK,
                sources=person.sources,
                awards=[
                    StudyAward(
                        award=a["award"],
                        year=a["year"],
                        giver=a["giver"],
                        url=a["url"],
                        source_kind=a["source_kind"],
                        note=a["note"],
                    )
                    for a in sorted(person.awards, key=lambda a: a["year"])
                ],
                book=person.book or "",
                papers=[
                    StudyPaper(
                        title=p["title"],
                        authors=p["authors"].split("; "),
                        year=p["year"],
                        doi=p["doi"],
                        url=p["url"],
                    )
                    for p in papers
                    if p["person_id"] == identity
                ],
                notebook=entry.get("notebook", ""),
            )
        )

    read = [row for row in lists.values() if row["status"] == "read"]
    return StudyPage(
        study=str(words["study"]),
        lists=len(lists),
        lists_read=len(read),
        universities=len({row["university"] for row in read}),
        countries=len({row["country"] for row in read}),
        books=shown,
        people=people,
    )
