"""RSS and Atom feeds the reader adds, and OPML to move them between programs.

The address is theirs, so nothing about it is trusted: the download is the one
Papers uses, which refuses private addresses at every redirect.
"""

from datetime import datetime
from xml.etree import ElementTree

from forge.lab.papers.feeds import ATOM, MAX_ITEMS, RSS, clean, parse, safe_url
from forge.shared.errors import FinThesisError

from .models import Found
from .sources import markets, rss_time, utc

DC_DATE = "{http://purl.org/dc/elements/1.1/}date"
MAX_FEEDS = 30


def _moment(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return rss_time(text)
    if len(text) == 10 or not moment.tzinfo:
        return moment.date().isoformat()
    return utc(moment)


def read(body: bytes) -> tuple[str, list[Found]]:
    """``(feed title, items)`` from RSS 2.0, RSS 1.0 or Atom."""
    root = parse(body)
    if root.tag == ATOM + "feed":
        title = clean(root.findtext(ATOM + "title"), 120)
        entries = root.findall(ATOM + "entry")
    else:
        title = clean(
            root.findtext("channel/title") or root.findtext(f"{RSS}channel/{RSS}title"), 120
        )
        entries = root.findall("channel/item") or root.findall(RSS + "item")
    found: list[Found] = []
    for entry in entries[:MAX_ITEMS]:
        prefix = ATOM if entry.tag == ATOM + "entry" else RSS if entry.tag == RSS + "item" else ""
        heading = clean(entry.findtext(prefix + "title"))
        if prefix == ATOM:
            links = entry.findall(ATOM + "link")
            link = next(
                (x.get("href", "") for x in links if x.get("rel", "alternate") == "alternate"), ""
            )
            when = entry.findtext(ATOM + "published") or entry.findtext(ATOM + "updated")
        else:
            link = entry.findtext(prefix + "link") or ""
            when = entry.findtext("pubDate") or entry.findtext(DC_DATE)
        url = safe_url(link)
        published = _moment(when or "")
        if heading and url and published:
            found.append(
                Found(
                    source_id=url,
                    published_at=published,
                    type="Other",
                    title=heading,
                    url=url,
                    markets=markets(heading),
                )
            )
    if not found and root.tag not in (ATOM + "feed", "rss") and not root.tag.endswith("RDF"):
        raise FinThesisError("That address is not an RSS or Atom feed.")
    return title, found


def opml_read(body: bytes) -> list[tuple[str, str]]:
    """``(address, name)`` for every HTTPS feed an OPML file lists."""
    root = parse(body)
    if root.tag != "opml":
        raise FinThesisError("That is not an OPML file.")
    found: dict[str, str] = {}
    for outline in root.iter("outline"):
        url = safe_url(outline.get("xmlUrl"))
        if url.startswith("https://"):
            found.setdefault(url, clean(outline.get("title") or outline.get("text"), 120))
    return list(found.items())


def opml_write(feeds: list[tuple[str, str]]) -> str:
    root = ElementTree.Element("opml", version="2.0")
    ElementTree.SubElement(ElementTree.SubElement(root, "head"), "title").text = "FinThesis feeds"
    body = ElementTree.SubElement(root, "body")
    for url, name in feeds:
        ElementTree.SubElement(body, "outline", type="rss", text=name, title=name, xmlUrl=url)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ElementTree.tostring(root, "unicode") + "\n"
