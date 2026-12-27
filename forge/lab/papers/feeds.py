"""Read the three feed formats. Everything here is untrusted text."""

import html
import re
from datetime import date
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from xml.parsers import expat

from forge.shared.errors import FinThesisError

from .models import Paper, PaperLink

MAX_BYTES = 10 * 1024**2
MAX_ITEMS = 2000
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
RSS = "{http://purl.org/rss/1.0/}"
DC = "{http://purl.org/dc/elements/1.1/}"
ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v(\d+))?")
DOI = re.compile(r"10\.\d{4,9}/\S+")


def parse(body: bytes) -> ElementTree.Element:
    """XML without a document type, so no entity can be declared or fetched."""
    if len(body) > MAX_BYTES:
        raise FinThesisError("The source sent more than Studio will read.")

    def refuse(*_: object) -> None:
        raise FinThesisError("The source sent XML with a document type, which is refused.")

    builder = ElementTree.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartDoctypeDeclHandler = refuse

    def name(value: str) -> str:
        return "{" + value if "}" in value else value

    parser.StartElementHandler = lambda tag, attrs: builder.start(
        name(tag), {name(key): value for key, value in attrs.items()}
    )
    parser.EndElementHandler = lambda tag: builder.end(name(tag))
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(body, True)
        return builder.close()
    except expat.ExpatError:
        raise FinThesisError("The source sent XML that could not be read.") from None


def clean(value: str | None, limit: int = 500) -> str:
    """Plain text on one line: no markup, control characters or unbounded length."""
    text = html.unescape(re.sub(r"<[^<>]{0,500}>", " ", value or ""))
    text = "".join(c for c in text if c.isprintable() or c.isspace())
    return " ".join(text.split())[:limit]


def safe_url(value: str | None) -> str:
    """Only http and https links with a host and no embedded sign-in."""
    text = (value or "").strip()
    if len(text) > 2000 or any(c.isspace() or not c.isprintable() for c in text):
        return ""
    try:
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
            return ""
    except ValueError:
        return ""
    return text


def code_links(text: str) -> list[str]:
    """Repositories the paper's own text points at."""
    found = re.findall(r"github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9_.-]{1,100})", text)
    names = (f"{owner}/{name.rstrip('.').removesuffix('.git')}" for owner, name in found)
    return list(dict.fromkeys(f"https://github.com/{name}" for name in names))[:5]


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None


def arxiv(body: bytes) -> list[Paper]:
    root = parse(body)
    papers: list[Paper] = []
    for entry in root.findall(ATOM + "entry")[:MAX_ITEMS]:
        identity = ARXIV_ID.search(entry.findtext(ATOM + "id") or "")
        title = clean(entry.findtext(ATOM + "title"))
        # An error answer is an entry too, with no paper id.
        if not identity or not title:
            continue
        key, version = identity.group(1), int(identity.group(2) or 1)
        doi = DOI.fullmatch(clean(entry.findtext(ARXIV + "doi")))
        journal = clean(entry.findtext(ARXIV + "journal_ref"))
        primary = entry.find(ARXIV + "primary_category")
        codes = [c.get("term", "") for c in entry.findall(ATOM + "category")]
        if primary is not None:
            codes.insert(0, primary.get("term", ""))
        papers.append(
            Paper(
                title=title,
                authors=[
                    name
                    for author in entry.findall(ATOM + "author")[:100]
                    if (name := clean(author.findtext(ATOM + "name"), 120))
                ],
                published=_day(entry.findtext(ATOM + "published")),
                updated=_day(entry.findtext(ATOM + "updated")),
                sources=["arxiv"],
                doi=doi.group(0).lower() if doi else "",
                arxiv_id=key,
                arxiv_version=version,
                links=[PaperLink(source="arxiv", url=f"https://arxiv.org/abs/{key}")],
                abstract=clean(entry.findtext(ATOM + "summary"), 6000),
                subjects=list(dict.fromkeys(clean(c, 40) for c in codes if c))[:20],
                comments=clean(entry.findtext(ARXIV + "comment")),
                journal=journal,
                # A journal reference is the author's own claim; do not repeat it as fact.
                status="unknown" if journal or doi else "preprint",
            )
        )
    return papers


def _handle(url: str) -> str:
    """The RePEc handle inside a NEP item link."""
    values = parse_qs(urlsplit(url).query).get("u", [])
    return clean(values[0], 200) if values and values[0].startswith("RePEc:") else ""


def nep(body: bytes, source: str) -> list[Paper]:
    papers: list[Paper] = []
    for item in parse(body).findall(RSS + "item")[:MAX_ITEMS]:
        title = clean(item.findtext(RSS + "title"))
        url = safe_url(item.findtext(RSS + "link"))
        if not title or not url:
            continue
        handle = _handle(url)
        preprint = ARXIV_ID.fullmatch(handle.removeprefix("RePEc:arx:papers:"))
        papers.append(
            Paper(
                title=title,
                authors=[
                    name
                    for node in item.findall(DC + "creator")[:100]
                    if (name := clean(node.text, 120))
                ],
                published=_day(item.findtext(DC + "date")),
                sources=[source],
                arxiv_id=preprint.group(1) if preprint else "",
                repec=handle,
                links=[PaperLink(source=source, url=url)],
                abstract=clean(item.findtext(RSS + "description"), 6000),
                subjects=[source],
                status="preprint" if preprint else "working_paper",
            )
        )
    return papers


def nber(body: bytes) -> list[Paper]:
    papers: list[Paper] = []
    for item in parse(body).findall("channel/item")[:MAX_ITEMS]:
        heading = clean(item.findtext("title"), 900)
        url = safe_url(item.findtext("link")).split("#")[0]
        number = re.search(r"/papers/(w\d+)$", url)
        title, _, names = heading.partition(" -- by ")
        if not title or not number:
            continue
        papers.append(
            Paper(
                title=title[:500],
                authors=[n for n in (clean(x, 120) for x in names.split(",")) if n],
                sources=["nber"],
                nber=number.group(1),
                links=[PaperLink(source="nber", url=url)],
                abstract=clean(item.findtext("description"), 6000),
                status="working_paper",
            )
        )
    return papers
