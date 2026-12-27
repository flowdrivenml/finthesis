"""Where a paper's code is, and only by evidence: never by a similar title."""

import re
from collections.abc import Iterable

from .feeds import ARXIV_ID
from .models import Paper

# A repository that names more papers than this is a reading list, not their code.
MOST = 20
_ARXIV = re.compile(rf"(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s?){ARXIV_ID.pattern}", re.IGNORECASE)
_DOI = re.compile(r"10\.\d{4,9}/[^\s\"'<>\]\[)(]+[^\s\"'<>\]\[)(.,;:]")


def mentioned(text: str) -> set[str]:
    """The papers a text names by identifier, as ``arxiv:…`` and ``doi:…``."""
    found = {f"arxiv:{match.group(1)}" for match in _ARXIV.finditer(text)}
    found |= {f"doi:{doi.lower()}" for doi in _DOI.findall(text)}
    return found if len(found) <= MOST else set()


def names(paper: Paper) -> list[str]:
    values = [("arxiv", paper.arxiv_id), ("doi", paper.doi)]
    return [f"{kind}:{value}" for kind, value in values if value]


def index(texts: Iterable[tuple[str, str]]) -> dict[str, set[str]]:
    """Identifier to repositories, from ``(repository, its stored text)`` pairs."""
    found: dict[str, set[str]] = {}
    for repository, text in texts:
        for name in mentioned(text):
            found.setdefault(name, set()).add(repository)
    return found
