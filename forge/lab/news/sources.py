"""The free sources, and how each one's answer becomes items.

Only the title, link, time, type and symbols are kept. Types come from the source's
own labels, and markets are symbols written exactly in the title.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, cast

from forge.lab.papers.feeds import MAX_ITEMS, clean, parse, safe_url
from forge.shared.errors import FinThesisError

from .models import Found, Kind

# A pair written in full, such as BTCUSDT. A lone quote currency is not a market.
SYMBOL = re.compile(r"(?<![\w/])[A-Z0-9]{2,20}(?:USDT|USDC)(?![\w/])")

BYBIT_TYPES: dict[str, Kind] = {
    "new_crypto": "Listing",
    "new_fiat_listings": "Listing",
    "delistings": "Delisting",
    "maintenance_updates": "Maintenance",
}


def utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def markets(title: str) -> list[str]:
    return list(dict.fromkeys(SYMBOL.findall(title)))[:20]


def bybit(body: bytes) -> list[Found]:
    try:
        answer = cast("dict[str, Any]", json.loads(body))
        if answer["retCode"] != 0:
            raise FinThesisError("Bybit refused the request.")
        rows = cast("list[dict[str, Any]]", answer["result"]["list"])[:MAX_ITEMS]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError("Bybit sent an answer Studio could not read.") from None
    found: list[Found] = []
    for row in rows:
        try:
            # When it went live; dateTimestamp is typed in by the author.
            published = utc(datetime.fromtimestamp(int(row["publishTime"]) / 1000, UTC))
            title = clean(str(row["title"]))
            url = safe_url(str(row["url"]))
            label = cast("dict[str, str]", row.get("type") or {})
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            continue
        if not title or not url or not int(row["publishTime"]):
            continue
        found.append(
            Found(
                source_id=url,
                published_at=published,
                type=BYBIT_TYPES.get(str(label.get("key")), "Other"),
                title=title,
                url=url,
                markets=markets(title),
                source_type=clean(str(label.get("title", "")), 80),
            )
        )
    return found


def _published(value: str) -> str:
    try:
        moment = parsedate_to_datetime(value.strip())
    except (ValueError, TypeError):
        return ""
    # Without a time zone the hour means nothing, so only the day is kept.
    return utc(moment) if moment.tzinfo else moment.date().isoformat()


def fed(body: bytes) -> list[Found]:
    found: list[Found] = []
    for item in parse(body).findall("channel/item")[:MAX_ITEMS]:
        title = clean(item.findtext("title"))
        url = safe_url(item.findtext("link"))
        published = _published(item.findtext("pubDate") or "")
        label = clean(item.findtext("category"), 80)
        if not title or not url or not published:
            continue
        kind: Kind = "Other"
        if "/newsevents/speech/" in url or "/newsevents/testimony/" in url:
            kind = "Speech"
        elif label == "Monetary Policy" and title == "Federal Reserve issues FOMC statement":
            kind = "Rate decision"
        found.append(
            Found(
                source_id=url,
                published_at=published,
                type=kind,
                title=title,
                url=url,
                source_type=label,
            )
        )
    return found


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    # Seconds between checks.
    every: int
    urls: tuple[str, ...]
    hosts: tuple[str, ...]
    read: Callable[[bytes], list[Found]]
    terms: str
    params: tuple[tuple[str, str], ...] = ()


_FED = "https://www.federalreserve.gov/feeds/"
SOURCES = (
    Source(
        "bybit",
        "Bybit",
        60,
        ("https://api.bybit.com/v5/announcements/index",),
        ("api.bybit.com",),
        bybit,
        "https://www.bybit.com/en/help-center/article/Terms-of-Service",
        (("locale", "en-US"), ("limit", "50")),
    ),
    Source(
        "fed",
        "Federal Reserve",
        300,
        tuple(
            _FED + name + ".xml"
            for name in ("press_monetary", "speeches", "testimony", "press_all")
        ),
        ("www.federalreserve.gov",),
        fed,
        "https://www.federalreserve.gov/disclaimer.htm",
    ),
)
