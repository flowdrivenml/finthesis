"""Binance announcements over its WebSocket, with a key that can only read.

Announcements are pushed as they happen, so anything sent while the connection
is down is missed; those times are recorded as gaps.
"""

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from typing import Any, cast
from urllib.parse import urlencode

from forge.lab.papers.feeds import clean

from .models import Found, Kind
from .sources import markets, utc_millis

URL = "wss://api.binance.com/sapi/wss"
TOPIC = "com_announcement_en"
# The server closes a connection after 24 hours.
LIFETIME = 23 * 3600
TYPES: dict[str, Kind] = {
    "New Cryptocurrency Listing": "Listing",
    "Delisting": "Delisting",
    "Maintenance Updates": "Maintenance",
}


def address(secret: str, *, millis: int, nonce: str) -> str:
    """The signed address: HMAC SHA256 over the parameters sorted by name."""
    values = {"random": nonce, "recvWindow": "30000", "timestamp": str(millis), "topic": TOPIC}
    text = urlencode(sorted(values.items()))
    signature = hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()
    return f"{URL}?{text}&signature={signature}"


def item(message: str | bytes) -> Found | None:
    """The announcement in a DATA message; the body is never kept."""
    try:
        outer = cast("dict[str, Any]", json.loads(message))
        if outer.get("type") != "DATA":
            return None
        data = cast("dict[str, Any]", json.loads(outer["data"]))
        published = utc_millis(data["publishDate"])
        title = clean(str(data["title"]))
        label = clean(str(data.get("catalogName", "")), 80)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError):
        return None
    if not title or not published:
        return None
    # No id or link is sent.
    identity = hashlib.sha256(f"{data['publishDate']} {title}".encode()).hexdigest()[:32]
    return Found(
        source_id=identity,
        published_at=published,
        type=TYPES.get(label, "Other"),
        title=title,
        url="",
        markets=markets(title),
        source_type=label,
    )


def listen(
    key: str,
    secret: str,
    receive: Callable[[Found | None], None],
    stopped: Callable[[], bool],
) -> None:
    """One connection, until it drops, is stopped or nears its lifetime.

    `receive(None)` says the connection is alive.
    """
    from websockets.sync.client import connect

    url = address(secret, millis=int(time.time() * 1000), nonce=secrets.token_hex(12))
    began = time.monotonic()
    with connect(
        url,
        additional_headers={"X-MBX-APIKEY": key},
        ping_interval=30,
        ping_timeout=30,
        open_timeout=20,
        max_size=2 * 1024**2,
    ) as socket:
        socket.send(json.dumps({"command": "SUBSCRIBE", "value": TOPIC}))
        while not stopped() and time.monotonic() - began < LIFETIME:
            try:
                message = socket.recv(timeout=5)
            except TimeoutError:
                receive(None)
                continue
            receive(item(message))
