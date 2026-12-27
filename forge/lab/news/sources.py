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

# A pair or contract written in full, such as BTCUSDT, XBTUSDTM or PNUT_USDC-PERP.
# A lone quote currency is not a market.
SYMBOL = re.compile(
    r"(?<![\w/-])"
    r"(?:[A-Z0-9]{2,20}(?:_USDC)?-(?:PERP|PERPETUAL)|[A-Z0-9]{2,20}(?:USDT|USDC)M?)"
    r"(?![\w/-])"
)

BYBIT_TYPES: dict[str, Kind] = {
    "new_crypto": "Listing",
    "new_fiat_listings": "Listing",
    "delistings": "Delisting",
    "maintenance_updates": "Maintenance",
}


def utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_millis(value: object) -> str:
    """Empty when the source gave no usable time."""
    stamp = int(str(value))
    return utc(datetime.fromtimestamp(stamp / 1000, UTC)) if stamp else ""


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


def _rows(body: bytes, name: str, *path: str) -> list[dict[str, Any]]:
    """The list inside an exchange's JSON answer."""
    try:
        value: Any = json.loads(body)
        for key in path:
            value = value[key]
        return cast("list[dict[str, Any]]", list(value))[:MAX_ITEMS]
    except (ValueError, KeyError, TypeError):
        raise FinThesisError(f"{name} sent an answer Studio could not read.") from None


def _item(
    identity: object, millis: object, title: object, url: str, kind: Kind, label: str
) -> Found | None:
    try:
        stamp = int(str(millis))
        published = utc(datetime.fromtimestamp(stamp / 1000, UTC))
    except (ValueError, OverflowError, OSError):
        return None
    text = clean(str(title or ""))
    if not stamp or not text or identity in (None, ""):
        return None
    return Found(
        source_id=str(identity),
        published_at=published,
        type=kind,
        title=text,
        url=url,
        markets=markets(text),
        source_type=clean(label, 80),
    )


def deribit(body: bytes) -> list[Found]:
    # No link and no category is given, and the body is never read.
    found = (
        _item(row.get("id"), row.get("publication_timestamp"), row.get("title"), "", "Other", "")
        for row in _rows(body, "Deribit", "result")
    )
    return [item for item in found if item]


KUCOIN_TYPES: dict[str, Kind] = {
    "new-listings": "Listing",
    "delistings": "Delisting",
    "maintenance-updates": "Maintenance",
}


def kucoin(body: bytes) -> list[Found]:
    found: list[Found] = []
    for row in _rows(body, "KuCoin", "data", "items"):
        value = row.get("annType")
        labels = [str(x) for x in cast("list[object]", value)] if isinstance(value, list) else []
        kind: Kind = "Other"
        for name in labels:
            if name in KUCOIN_TYPES:
                kind = KUCOIN_TYPES[name]
                break
        url = safe_url(str(row.get("annUrl", "")))
        label = ", ".join(x for x in labels if x != "latest-announcements")
        item = _item(row.get("annId"), row.get("cTime"), row.get("annTitle"), url, kind, label)
        if item and url:
            found.append(item)
    return found


BITGET_TYPES: dict[str, Kind] = {
    "coin_listings": "Listing",
    "symbol_delisting": "Delisting",
    "maintenance_system_updates": "Maintenance",
}


def bitget(body: bytes) -> list[Found]:
    found: list[Found] = []
    for row in _rows(body, "Bitget", "data", "list"):
        label = str(row.get("annType", ""))
        url = safe_url(str(row.get("annUrl", "")))
        item = _item(
            row.get("annId"),
            row.get("createdTime"),
            row.get("annTitle"),
            url,
            BITGET_TYPES.get(label, "Other"),
            label,
        )
        if item and url:
            found.append(item)
    return found


def ecb(body: bytes) -> list[Found]:
    found: list[Found] = []
    for item in parse(body).findall("channel/item")[:MAX_ITEMS]:
        title = clean(item.findtext("title"))
        url = safe_url(item.findtext("link"))
        published = rss_time(item.findtext("pubDate") or "")
        # Research publications belong in Papers.
        if not title or not url or not published or "/pub/" in url:
            continue
        kind: Kind = "Other"
        label = ""
        if "/press/stats/" in url:
            kind, label = "Economic release", "Statistical press release"
        elif "/press/key/" in url:
            kind, label = "Speech", "Speech"
        elif "/press/pr/" in url and title == "Monetary policy decisions":
            kind, label = "Rate decision", "Press release"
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


def rss_time(value: str) -> str:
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
        published = rss_time(item.findtext("pubDate") or "")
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
    # Sent only to this source, which requires a way to reach the reader.
    needs_contact: bool = False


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
    Source(
        "deribit",
        "Deribit",
        60,
        ("https://www.deribit.com/api/v2/public/get_announcements",),
        ("www.deribit.com",),
        deribit,
        "https://support.deribit.com/hc/en-us/sections/25944530944285-Terms-Of-Service-Overview",
        (("count", "50"),),
    ),
    Source(
        "kucoin",
        "KuCoin",
        60,
        ("https://api.kucoin.com/api/v3/announcements",),
        ("api.kucoin.com",),
        kucoin,
        "https://www.kucoin.com/support/47185419968079",
        (("currentPage", "1"), ("pageSize", "50"), ("lang", "en_US")),
    ),
    Source(
        "bitget",
        "Bitget",
        60,
        ("https://api.bitget.com/api/v2/public/annoucements",),
        ("api.bitget.com",),
        bitget,
        "https://www.bitget.com/terms/legal/360014944032",
        (("language", "en_US"), ("limit", "10")),
    ),
    Source(
        "ecb",
        "European Central Bank",
        300,
        (
            "https://www.ecb.europa.eu/rss/press.html",
            "https://www.ecb.europa.eu/rss/statpress.html",
        ),
        ("www.ecb.europa.eu",),
        ecb,
        "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html",
    ),
    # Read per followed company; see sec.py.
    Source(
        "sec",
        "SEC filings",
        600,
        (),
        ("www.sec.gov", "data.sec.gov"),
        lambda _: [],
        "https://www.sec.gov/privacy.htm",
        needs_contact=True,
    ),
)
