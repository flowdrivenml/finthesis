"""What a post must not carry: keys, private folders, emails and data.

A help for reading the text once more. It finds the common shapes and cannot
find everything, and Studio says so.
"""

import re
from collections.abc import Collection, Iterator

from pydantic import BaseModel

from forge.lab.projects import portable

_KEY = re.compile(
    r"\bAKIA[0-9A-Z]{16}\b|\bPK[A-Z0-9]{18,}\b|\bAIza[0-9A-Za-z_-]{35}"
    r"|\bxox[abprs]-[0-9A-Za-z-]{10,}|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"
)
_LONG = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{32,}(?![A-Za-z0-9])")
_FOLDER = re.compile(r"(?<![\w/])~/\S+|\\\\[\w.-]+\\\S+|[A-Za-z]:\\\S+|/(?:home|Users)/\S+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_FILE = re.compile(
    r"(?i)\b[\w-][\w.-]*\.(?:csv|tsv|parquet|zip|gz|jsonl?|xlsx?|feather|arrow|h5|hdf5|db"
    r"|sqlite|pkl|pickle|ipynb|py|toml|env)\b"
)
# Four or more values with separators between them, as a row of a data file has.
_ROW = re.compile(r"(?:-?\d[\d.:T-]*[ \t]*[,;|\t][ \t]*){3,}-?\d[\d.:T-]*")
_MEASURED = re.compile(r"\d\.\d|\d{10}|\d{4}-\d\d-\d\d")


class CommunityFinding(BaseModel):
    field: str
    what: str
    excerpt: str
    # A key: there is no way to send it anyway.
    blocking: bool


def _found(text: str, names: Collection[str]) -> Iterator[tuple[str, int, int]]:
    for credential, start, end in portable.private_spans(text):
        yield "a key or password" if credential else "a private folder", start, end
    for found in _KEY.finditer(text):
        yield "a key or password", *found.span()
    for found in _LONG.finditer(text):
        value = found[0]
        mixed = all(re.search(kind, value) for kind in ("[a-z]", "[A-Z]", "[0-9]"))
        yield "a key or password" if mixed else "something that may be a key", *found.span()
    for pattern, what in ((_FOLDER, "a private folder"), (_EMAIL, "an email address")):
        for found in pattern.finditer(text):
            yield what, *found.span()
    for found in _FILE.finditer(text):
        yield "a file name", *found.span()
    for name in names:
        if (start := text.find(name)) >= 0:
            yield "the name of a dataset on your computer", start, start + len(name)
    for found in _ROW.finditer(text):
        if _MEASURED.search(found[0]):
            yield "what looks like rows of data", *found.span()


def check(fields: dict[str, str], names: Collection[str] = ()) -> list[CommunityFinding]:
    """Every finding in every field, one of each kind for a field."""
    results: list[CommunityFinding] = []
    for field, text in fields.items():
        seen: set[str] = set()
        for what, start, end in _found(text, names):
            if what in seen:
                continue
            seen.add(what)
            blocking = what == "a key or password"
            excerpt = " ".join(text[start:end].split())[:60]
            # A key is not repeated on screen in full.
            if blocking or what == "something that may be a key":
                excerpt = excerpt[:12] + "…"
            results.append(
                CommunityFinding(field=field, what=what, excerpt=excerpt, blocking=blocking)
            )
    return results
