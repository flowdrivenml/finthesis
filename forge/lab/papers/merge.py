"""One record per paper: by DOI, then arXiv id, then careful title and authors.

When unsure, two records stay two.
"""

import re
import unicodedata

from .models import Paper

# Which source's title, abstract and dates are kept.
_RANK = {"arxiv": 0, "nber": 2}


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", folded.lower()))


def _surname(name: str) -> str:
    """Handles both "Ada Lovelace" and "Lovelace, Ada"."""
    family = name.split(",")[0] if "," in name else (name.split() or [""])[-1]
    return _plain(family)


def title_key(paper: Paper) -> str:
    key = _plain(paper.title)
    # Short titles repeat across unrelated papers.
    return key if len(key.split()) >= 4 else ""


def same_people(a: Paper, b: Paper) -> bool:
    first, second = ({_surname(n) for n in p.authors} - {""} for p in (a, b))
    if not first or not second or len(first) != len(second):
        return False
    return first == second


def same(a: Paper, b: Paper) -> bool:
    for field in ("doi", "arxiv_id", "repec", "nber"):
        first, second = getattr(a, field), getattr(b, field)
        if first and first == second:
            return True
    # Different identifiers of one kind mean different works.
    if (a.doi and b.doi and a.doi != b.doi) or (
        a.arxiv_id and b.arxiv_id and a.arxiv_id != b.arxiv_id
    ):
        return False
    key = title_key(a)
    return bool(key) and key == title_key(b) and same_people(a, b)


def join(a: Paper, b: Paper) -> Paper:
    """`b` added to `a`; the better source and the newer version win."""
    if b.arxiv_id and b.arxiv_id == a.arxiv_id and b.arxiv_version > a.arxiv_version:
        a, b = b, a
    elif _RANK.get(b.sources[0], 1) < _RANK.get(a.sources[0], 1):
        a, b = b, a
    values = a.model_dump()
    for field, value in b.model_dump().items():
        if values[field] in ("", None, []):
            values[field] = value
    for key in ("code_links", "listed_code"):
        values[key] = list(dict.fromkeys([*getattr(a, key), *getattr(b, key)]))
    values["sources"] = list(dict.fromkeys([*a.sources, *b.sources]))
    values["links"] = list({link.url: link for link in [*a.links, *b.links]}.values())
    values["subjects"] = list(dict.fromkeys([*a.subjects, *b.subjects]))
    values["classic"] = a.classic or b.classic
    # Counts only grow, so the larger one is the newer.
    counts = [count for count in (a.citations, b.citations) if count is not None]
    values["citations"] = max(counts, default=None)
    if "published" in (a.status, b.status):
        values["status"] = "published"
    # A preprint listed by RePEc is still a preprint.
    elif "preprint" in (a.status, b.status):
        values["status"] = "preprint"
    if a.published and b.published and a.arxiv_id and "arxiv" not in a.sources:
        values["published"] = min(a.published, b.published)
    return Paper.model_validate(values)


class Index:
    """Records found by identifier or title, so merging stays quick."""

    def __init__(self, papers: list[Paper]) -> None:
        self.papers = list(papers)
        self._at: dict[str, list[int]] = {}
        for index, paper in enumerate(self.papers):
            self._note(index, paper)

    @staticmethod
    def _keys(paper: Paper) -> list[str]:
        values = [
            ("doi", paper.doi),
            ("arxiv", paper.arxiv_id),
            ("repec", paper.repec),
            ("nber", paper.nber),
            ("title", title_key(paper)),
        ]
        return [f"{kind}:{value}" for kind, value in values if value]

    def _note(self, index: int, paper: Paper) -> None:
        for key in self._keys(paper):
            found = self._at.setdefault(key, [])
            if index not in found:
                found.append(index)

    def add(self, new: Paper) -> Paper | None:
        """Merge `new` in. Returns the record it joined, if it did."""
        for key in self._keys(new):
            for index in self._at.get(key, []):
                old = self.papers[index]
                if same(old, new):
                    self.papers[index] = join(old, new)
                    self._note(index, self.papers[index])
                    return old
        self.papers.append(new)
        self._note(len(self.papers) - 1, new)
        return None
