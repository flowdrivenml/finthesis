"""Search and verify apps through Flathub's public API, only when asked.

Flathub publishes no rules specific to its API. Studio asks only after the user
searches or installs, keeps answers for a day and names itself.
"""

import re
import threading
import time
from typing import Any, cast

import httpx
from pydantic import BaseModel

from forge.shared.errors import FinThesisError
from forge.studio.apps.catalogue import FLATHUB_ID

API = "https://flathub.org/api/v2"
DAY = 24 * 3600
HEADERS = {"User-Agent": "FinThesis-Studio"}
CATEGORIES = ("development", "science")
ICON_HOST = "https://dl.flathub.org/"
ENTRIES = 256


class FlathubApp(BaseModel):
    id: str
    name: str
    sentence: str
    license: str
    developer: str
    open_source: bool
    # Whether the publisher has verified this package.
    verified: bool
    installed: bool = False


def valid(app: str) -> bool:
    return len(app) <= 255 and bool(re.fullmatch(FLATHUB_ID, app))


def _object(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _text(value: object, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


class Flathub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}
        self.icons: dict[str, str] = {}

    def _cached(self, key: str) -> Any:
        with self._lock:
            saved = self._cache.get(key)
        return saved[1] if saved and time.monotonic() - saved[0] < DAY else None

    def _keep(self, key: str, value: Any) -> None:
        with self._lock:
            while len(self._cache) >= ENTRIES:
                del self._cache[next(iter(self._cache))]
            self._cache[key] = (time.monotonic(), value)

    def _request(self, method: str, path: str, **data: Any) -> Any:
        try:
            reply = httpx.request(method, API + path, headers=HEADERS, timeout=10, **data)
            if reply.status_code == 404:
                return None
            reply.raise_for_status()
            return reply.json()
        except (httpx.HTTPError, ValueError):
            raise FinThesisError(
                "Flathub could not be reached. Check your internet connection and try again."
            ) from None

    def _app(self, app: str, data: dict[str, Any], verified: object) -> FlathubApp | None:
        license = _text(data.get("project_license"), 200)
        if not valid(app) or not license or not _text(data.get("name"), 80):
            return None
        icon = _text(data.get("icon"), 500)
        if icon.startswith(ICON_HOST):
            self.icons[app] = icon
        # "LicenseRef-proprietary=https://…" is how AppStream marks closed software.
        if license.startswith("LicenseRef-proprietary"):
            license = "Proprietary"
        return FlathubApp(
            id=app,
            name=_text(data.get("name"), 80),
            sentence=_text(data.get("summary"), 200),
            license=license,
            developer=_text(data.get("developer_name"), 100),
            open_source=data.get("is_free_license") is True,
            verified=verified is True,
        )

    def search(self, query: str) -> list[FlathubApp]:
        query = " ".join(query.split())[:80]
        if len(query) < 2:
            raise FinThesisError("Type at least two letters to search Flathub.")
        key = "search:" + query.lower()
        if (saved := self._cached(key)) is not None:
            return saved
        found: dict[str, FlathubApp] = {}
        for category in CATEGORIES:
            reply = self._request(
                "POST",
                "/search",
                json={
                    "query": query,
                    "filters": [{"filterType": "main_categories", "value": category}],
                    "hits_per_page": 20,
                },
            )
            for raw in _list(_object(reply).get("hits")):
                hit = _object(raw)
                app = _text(hit.get("app_id"), 255)
                if item := self._app(app, hit, hit.get("verification_verified")):
                    found.setdefault(app, item)
        result = list(found.values())[:30]
        self._keep(key, result)
        return result

    def app(self, app: str) -> FlathubApp:
        """One developer or science app that really is on Flathub."""
        if not valid(app):
            raise FinThesisError("That is not a Flathub app ID.")
        key = "app:" + app
        if saved := self._cached(key):
            return saved
        data = _object(self._request("GET", "/appstream/" + app))
        if data.get("id") != app:
            raise FinThesisError("That app is not on Flathub.")
        categories = {str(item).lower() for item in _list(data.get("categories"))}
        if not categories & set(CATEGORIES):
            raise FinThesisError("Studio installs only developer and science apps.")
        status = _object(self._request("GET", f"/verification/{app}/status"))
        item = self._app(app, data, status.get("verified"))
        if not item:
            raise FinThesisError("Flathub does not give a license for that app.")
        self._keep(key, item)
        return item
