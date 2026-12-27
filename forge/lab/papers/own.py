"""Feeds the reader adds. The address is theirs, so nothing about it is trusted.

HTTPS only, public addresses only, and every redirect is checked again. The request
goes to the address that was checked, so a name cannot change its answer in between.
"""

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from forge.shared.errors import FinThesisError

from .feeds import ATOM, DC, MAX_BYTES, MAX_ITEMS, RSS, clean, parse, safe_url
from .fetch import AGENT
from .models import Paper, PaperLink
from .readers import _day  # pyright: ignore[reportPrivateUsage]

type Resolve = Callable[[str], list[str]]


def resolve(host: str) -> list[str]:
    try:
        found = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FinThesisError("That address could not be found.") from None
    return [str(item[4][0]) for item in found]


def public(url: str, lookup: Resolve = resolve) -> str:
    """One public IP address for an HTTPS URL, or a refusal."""
    if not safe_url(url):
        raise FinThesisError("Enter a full https:// address.")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.port not in (None, 443):
        raise FinThesisError("Feeds must use https on the usual port.")
    addresses = lookup(parts.hostname or "")
    for text in addresses:
        address = ipaddress.ip_address(text.split("%")[0])
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global or address.is_multicast:
            raise FinThesisError("Studio does not read addresses on this computer or network.")
    if not addresses:
        raise FinThesisError("That address could not be found.")
    return addresses[0]


def download(client: httpx.Client, url: str, lookup: Resolve = resolve) -> bytes:
    for _ in range(4):
        address = public(url, lookup)
        parts = urlsplit(url)
        host = parts.hostname or ""
        pinned = f"[{address}]" if ":" in address else address
        try:
            with client.stream(
                "GET",
                urlunsplit(("https", pinned, parts.path or "/", parts.query, "")),
                headers={"User-Agent": AGENT, "Host": host},
                extensions={"sni_hostname": host},
                follow_redirects=False,
            ) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code != 200:
                    raise FinThesisError(f"The feed answered with error {response.status_code}.")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FinThesisError("The feed is larger than Studio will read.")
                return bytes(body)
        except httpx.HTTPError:
            raise FinThesisError("The feed could not be reached.") from None
    raise FinThesisError("The feed redirected too many times.")


def read(body: bytes, source: str) -> tuple[str, list[Paper]]:
    """``(feed title, entries)`` from RSS 2.0, RSS 1.0 or Atom."""
    root = parse(body)
    if root.tag == ATOM + "feed":
        name = clean(root.findtext(ATOM + "title"), 120)
        items = [
            (
                e.findtext(ATOM + "title"),
                next(
                    (
                        link.get("href")
                        for link in e.findall(ATOM + "link")
                        if link.get("rel", "alternate") == "alternate"
                    ),
                    None,
                ),
                e.findtext(ATOM + "summary") or e.findtext(ATOM + "content"),
                e.findtext(ATOM + "published") or e.findtext(ATOM + "updated"),
                [a.findtext(ATOM + "name") for a in e.findall(ATOM + "author")],
            )
            for e in root.findall(ATOM + "entry")
        ]
    else:
        modern = root.find("channel")
        old = root.find(RSS + "channel")
        if modern is None and old is None:
            raise FinThesisError("That address is not an RSS or Atom feed.")
        prefix = "" if modern is not None else RSS
        name = clean(
            (modern if modern is not None else root.find(RSS + "channel")).findtext(  # pyright: ignore[reportOptionalMemberAccess]
                prefix + "title"
            ),
            120,
        )
        found = modern.findall("item") if modern is not None else root.findall(RSS + "item")
        items = [
            (
                e.findtext(prefix + "title"),
                e.findtext(prefix + "link"),
                e.findtext(prefix + "description"),
                e.findtext("pubDate") or e.findtext(DC + "date"),
                [c.text for c in e.findall(DC + "creator")],
            )
            for e in found
        ]
    papers: list[Paper] = []
    for heading, link, summary, when, people in items[:MAX_ITEMS]:
        title, url = clean(heading), safe_url(link)
        if not title or not url:
            continue
        papers.append(
            Paper(
                title=title,
                authors=[n for x in people[:100] if (n := clean(x, 120))],
                published=_day(when or ""),
                sources=[source],
                links=[PaperLink(source=source, url=url)],
                abstract=clean(summary, 3000),
            )
        )
    return name or "Untitled feed", papers
