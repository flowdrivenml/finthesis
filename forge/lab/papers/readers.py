"""Central banks, Crossref and Hugging Face. Everything here is untrusted text."""

import json
import re
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Any, cast
from urllib.parse import quote

from forge.shared.errors import FinThesisError

from .feeds import ARXIV_ID, DC, DOI, MAX_ITEMS, RSS, clean, parse, safe_url
from .models import Paper, PaperLink


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(value).date()
    except (TypeError, ValueError):
        return None


def _names(text: str) -> list[str]:
    """ "A, B, and C" as three names."""
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", clean(text, 2000))
    return [name[:120] for name in parts if name][:100]


def fed(body: bytes, source: str) -> list[Paper]:
    """Each description is the authors, a blank line and the abstract."""
    papers: list[Paper] = []
    for item in parse(body).findall("channel/item")[:MAX_ITEMS]:
        title = re.sub(r"^(FEDS|IFDP) Paper:\s*", "", clean(item.findtext("title")))
        url = safe_url(item.findtext("link"))
        if not title or not url:
            continue
        authors, _, abstract = (item.findtext("description") or "").partition("<br><br>")
        papers.append(
            Paper(
                title=title,
                authors=_names(authors),
                published=_day(item.findtext("pubDate") or ""),
                sources=[source],
                links=[PaperLink(source=source, url=url)],
                abstract=clean(abstract, 6000),
                status="working_paper",
            )
        )
    return papers


def bis(body: bytes) -> list[Paper]:
    papers: list[Paper] = []
    for item in parse(body).findall(RSS + "item")[:MAX_ITEMS]:
        title = clean(item.findtext(RSS + "title"))
        url = safe_url(item.findtext(RSS + "link"))
        if not title or not url:
            continue
        working = "/working-paper-" in url
        papers.append(
            Paper(
                title=title,
                authors=[
                    name
                    for node in item.findall(DC + "creator")[:100]
                    if (name := clean(node.text, 120))
                ],
                published=_day(item.findtext(DC + "date") or ""),
                sources=["bis"],
                links=[PaperLink(source="bis", url=url)],
                abstract=clean(item.findtext(RSS + "description"), 6000),
                status="working_paper" if working else "unknown",
            )
        )
    return papers


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise FinThesisError("The source sent data that could not be read.") from None


def _person(value: dict[str, Any]) -> str:
    name = " ".join(str(value.get(k) or "") for k in ("given", "family")).strip()
    name = clean(name or str(value.get("name") or ""), 120)
    return name.title() if name.isupper() else name


# Journal notices that Crossref files as articles.
NOTICES = re.compile(
    r"^(announcements?|issue information|front matter|back matter|miscellanea|editorial board|"
    r"contents|american finance association|forthcoming (papers|articles)|erratum.*|corrigendum.*|retraction.*)$",
    re.IGNORECASE,
)


def crossref(body: bytes, source: str, *, journal: str = "", classic: bool = False) -> list[Paper]:
    """Works from Crossref. Abstracts are neither asked for nor kept."""
    try:
        items = cast("list[dict[str, Any]]", _json(body)["message"]["items"])[:MAX_ITEMS]
        papers: list[Paper] = []
        for item in items:
            doi = clean(str(item.get("DOI") or ""), 200).lower()
            title = clean(next(iter(item.get("title") or []), ""))
            if not title or NOTICES.match(title) or not DOI.fullmatch(doi):
                continue
            published = cast("dict[str, Any]", item.get("published") or {})
            parts = cast("list[list[int]]", published.get("date-parts") or [[]])[0]
            # A year alone is not a day: the day the record appeared is nearer.
            if len(parts) < 3 and not journal:
                created = cast("dict[str, Any]", item.get("created") or {})
                parts = cast("list[list[int]]", created.get("date-parts") or [parts])[0]
            try:
                year, month, number = [int(x) for x in [*parts, 1, 1][:3]]
                day = date(year, month, number) if parts else None
            except (TypeError, ValueError):
                day = None
            count = item.get("is-referenced-by-count")
            name = clean(next(iter(item.get("container-title") or []), ""), 200) or journal
            papers.append(
                Paper(
                    title=title,
                    authors=[
                        n
                        for x in cast("list[dict[str, Any]]", item.get("author") or [])[:100]
                        if (n := _person(x))
                    ],
                    published=day,
                    sources=[source],
                    doi=doi,
                    links=[PaperLink(source=source, url="https://doi.org/" + quote(doi, "/():;"))],
                    journal=name if journal else "",
                    subjects=[source.split("-")[0]],
                    status="published" if journal else "working_paper",
                    citations=count if journal and isinstance(count, int) else None,
                    classic=classic,
                )
            )
        return papers
    except (KeyError, TypeError, AttributeError, StopIteration):
        raise FinThesisError("The source sent data that could not be read.") from None


def huggingface(body: bytes, *, now: date | None = None) -> list[Paper]:
    """Community-picked papers. Each is an arXiv record."""
    papers: list[Paper] = []
    try:
        for entry in cast("list[dict[str, Any]]", _json(body))[:MAX_ITEMS]:
            paper = cast("dict[str, Any]", entry["paper"])
            key = ARXIV_ID.fullmatch(str(paper.get("id") or ""))
            title = clean(str(paper.get("title") or ""))
            if not key or not title:
                continue
            code = safe_url(str(paper.get("githubRepo") or ""))
            papers.append(
                Paper(
                    title=title,
                    authors=[
                        n
                        for x in cast("list[dict[str, Any]]", paper.get("authors") or [])[:100]
                        if (n := clean(str(x.get("name") or ""), 120))
                    ],
                    published=_day(str(paper.get("publishedAt") or "")),
                    sources=["hf"],
                    arxiv_id=key.group(1),
                    links=[
                        PaperLink(source="hf", url=f"https://huggingface.co/papers/{key.group(1)}")
                    ],
                    abstract=clean(str(paper.get("summary") or ""), 6000),
                    status="preprint",
                    listed_code=[code] if code.startswith("https://github.com/") else [],
                )
            )
    except (KeyError, TypeError, AttributeError):
        raise FinThesisError("The source sent data that could not be read.") from None
    return papers


def today() -> date:
    return datetime.now(UTC).date()
