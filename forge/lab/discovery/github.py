"""Bounded, read-only access to the official GitHub REST API.

Requests go only to ``api.github.com`` and ``avatars.githubusercontent.com``.
Redirects are followed only within the API host. Calls are unauthenticated
unless a token provider is supplied; no token is read from the environment.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import urlsplit

import httpx

from forge.lab.environments.package_index import mapping, sequence
from forge.shared.errors import FinThesisError

from .models import Repository

API = "https://api.github.com"
AVATARS = "https://avatars.githubusercontent.com"
USERNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
FULL_NAME = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
MAX_BODY = 4 * 1024 * 1024
MAX_README = 1024 * 1024
MAX_AVATAR = 256 * 1024
PER_PAGE = 100
SEARCH_WINDOW = 1000  # GitHub never serves search results beyond this position.


class GitHubError(FinThesisError):
    """A request GitHub rejected or answered unusably."""


class Offline(GitHubError):
    """GitHub could not be reached."""


class NotFound(GitHubError):
    """The requested resource does not exist or is not public."""


class RateLimited(GitHubError):
    def __init__(self, resource: str, retry_at: float) -> None:
        self.resource = resource
        self.retry_at = retry_at
        super().__init__("GitHub's request limit is reached. Try again shortly.")


@dataclass
class Reply:
    data: Any = None
    etag: str | None = None
    not_modified: bool = False
    has_next: bool = False


@dataclass
class SearchResult:
    repositories: list[Repository] = field(default_factory=list[Repository])
    total: int = 0
    incomplete: bool = False
    etag: str | None = None
    not_modified: bool = False
    has_next: bool = False


def _text(value: object, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()[:limit]


def _count(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _web_url(value: object) -> str | None:
    text = _text(value, 500)
    if not text:
        return None
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username:
        return None
    return text


def repository(value: object) -> Repository | None:
    """Convert one untrusted API object, or ``None`` when it is unusable."""
    if not isinstance(value, dict):
        return None
    item = cast(dict[str, Any], value)
    identity, full_name = item.get("id"), item.get("full_name")
    owner = item.get("owner")
    if (
        not isinstance(identity, int)
        or not isinstance(full_name, str)
        or not FULL_NAME.fullmatch(full_name)
        or not isinstance(owner, dict)
        or item.get("private")
    ):
        return None
    person = cast(dict[str, Any], owner)
    login, name = full_name.split("/", 1)
    license_value = item.get("license")
    spdx = None
    if isinstance(license_value, dict):
        spdx = _text(cast(dict[str, Any], license_value).get("spdx_id"), 40)
        if spdx == "NOASSERTION":
            spdx = "Other"
    topics_value = item.get("topics")
    topics = (
        [t for t in cast(list[object], topics_value) if isinstance(t, str) and len(t) <= 50]
        if isinstance(topics_value, list)
        else []
    )
    return Repository(
        id=identity,
        full_name=full_name,
        owner=login,
        owner_id=_count(person.get("id")),
        name=name,
        description=_text(item.get("description"), 600),
        language=_text(item.get("language"), 40),
        topics=topics[:30],
        stars=_count(item.get("stargazers_count")),
        forks=_count(item.get("forks_count")),
        license=spdx,
        archived=bool(item.get("archived")),
        fork=bool(item.get("fork")),
        created_at=_text(item.get("created_at"), 40),
        pushed_at=_text(item.get("pushed_at"), 40),
        homepage=_web_url(item.get("homepage")),
        default_branch=_text(item.get("default_branch"), 200),
    )


class GitHub:
    def __init__(
        self,
        client_factory: Callable[[], httpx.Client] | None = None,
        *,
        clock: Callable[[], float] = time.time,
        token: Callable[[], str | None] = lambda: None,
        expired: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._factory = client_factory or self._new_client
        self._clock = clock
        self._token = token
        self._expired = expired
        self._pinned = threading.local()
        self.limits: dict[str, tuple[int, float]] = {}

    @staticmethod
    def _new_client() -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(15, connect=5),
            follow_redirects=False,
            headers={"User-Agent": "FinThesis-Studio-Discover"},
        )

    def _current(self) -> str | None:
        held: list[str | None] | None = getattr(self._pinned, "token", None)
        return held[0] if held else self._token()

    @contextmanager
    def using(self, token: str | None) -> Generator[None]:
        """Keep one login, or none, for everything this thread asks meanwhile."""
        before = getattr(self._pinned, "token", None)
        self._pinned.token = [token]
        try:
            yield
        finally:
            self._pinned.token = before

    def pinned(self) -> AbstractContextManager[None]:
        return self.using(self._token())

    def authenticated(self) -> bool:
        return bool(self._current())

    def user(self, token: str) -> tuple[str, int]:
        with self.using(token):
            data = mapping(self._json("/user").data)
        login = data.get("login")
        if not isinstance(login, str) or not USERNAME.fullmatch(login):
            raise GitHubError("GitHub returned an unreadable account.")
        return login, _count(data.get("id"))

    def wait_seconds(self, resource: str) -> float:
        remaining, reset = self.limits.get(resource, (1, 0.0))
        return max(0.0, reset - self._clock()) if remaining <= 0 else 0.0

    def _record(self, response: httpx.Response, resource: str) -> None:
        remaining = response.headers.get("x-ratelimit-remaining", "")
        reset = response.headers.get("x-ratelimit-reset", "")
        if remaining.isdecimal() and reset.isdecimal():
            self.limits[resource] = (int(remaining), float(reset))

    def _limited(self, response: httpx.Response, body: bytes, resource: str) -> float | None:
        if response.status_code not in (403, 429):
            return None
        after = response.headers.get("retry-after", "")
        if after.isdecimal():
            return self._clock() + int(after)
        if response.headers.get("x-ratelimit-remaining") == "0":
            return self.limits.get(resource, (0, self._clock() + 60))[1]
        if response.status_code == 429 or b"rate limit" in body.lower():
            return self._clock() + 60  # Secondary limit without a stated delay.
        return None

    def _get(
        self,
        url: str,
        *,
        resource: str,
        params: Mapping[str, str | int] | None = None,
        accept: str = "application/vnd.github+json",
        etag: str | None = None,
        limit: int = MAX_BODY,
    ) -> tuple[httpx.Response, bytes]:
        wait = self.wait_seconds(resource)
        if wait > 0:
            raise RateLimited(resource, self._clock() + wait)
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
        if etag:
            headers["If-None-Match"] = etag
        token = self._current()
        if token and url.startswith(API + "/"):
            headers["Authorization"] = "Bearer " + token
        try:
            with self._factory() as client:
                for _ in range(3):
                    with client.stream("GET", url, params=params, headers=headers) as response:
                        if response.status_code in (301, 302, 307):
                            location = response.headers.get("location", "")
                            if not location.startswith(API + "/"):
                                raise GitHubError("GitHub redirected outside its API.")
                            url, params = location, None
                            continue
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > limit:
                                raise GitHubError("GitHub's response exceeds the size limit.")
                    break
                else:
                    raise GitHubError("GitHub redirected too many times.")
        except httpx.HTTPError as exc:
            raise Offline("GitHub cannot be reached. Showing the local catalogue.") from exc
        content = bytes(body)
        if response.status_code == 401 and "Authorization" in headers:
            assert token
            self._expired(token)
            self.limits.clear()
            with self.using(None):
                return self._get(
                    url, resource=resource, params=params, accept=accept, etag=etag, limit=limit
                )
        self._record(response, resource)
        retry_at = self._limited(response, content, resource)
        if retry_at is not None:
            self.limits[resource] = (0, retry_at)
            raise RateLimited(resource, retry_at)
        if response.status_code == 404:
            raise NotFound("GitHub has no public resource at this address.")
        if response.status_code not in (200, 304):
            raise GitHubError(f"GitHub answered with status {response.status_code}.")
        return response, content

    def _json(
        self,
        path: str,
        *,
        resource: str = "core",
        params: Mapping[str, str | int] | None = None,
        etag: str | None = None,
    ) -> Reply:
        response, body = self._get(API + path, resource=resource, params=params, etag=etag)
        if response.status_code == 304:
            return Reply(etag=etag, not_modified=True)
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise GitHubError("GitHub returned an unreadable response.") from exc
        return Reply(
            data=data,
            etag=response.headers.get("etag"),
            has_next='rel="next"' in response.headers.get("link", ""),
        )

    def search(
        self, query: str, *, page: int = 1, etag: str | None = None, sort: str = "stars"
    ) -> SearchResult:
        """One page of repository search. Results are ranked and never exhaustive."""
        params: dict[str, str | int] = {"q": query, "per_page": PER_PAGE, "page": page}
        if sort:
            params["sort"] = sort
        reply = self._json("/search/repositories", resource="search", params=params, etag=etag)
        if reply.not_modified:
            return SearchResult(etag=etag, not_modified=True)
        data = mapping(reply.data)
        items = data.get("items")
        if not isinstance(items, list):
            raise GitHubError("GitHub returned an unreadable search response.")
        found = [repository(item) for item in cast(list[object], items)]
        return SearchResult(
            repositories=[item for item in found if item],
            total=_count(data.get("total_count")),
            incomplete=bool(data.get("incomplete_results")),
            etag=reply.etag,
            has_next=reply.has_next and page * PER_PAGE < SEARCH_WINDOW,
        )

    def repository(self, identity: int) -> Repository:
        """Look up by stable identifier, which survives renames and transfers."""
        found = repository(self._json(f"/repositories/{int(identity)}").data)
        if not found:
            raise NotFound("This repository is no longer public.")
        return found

    def repository_named(self, full_name: str) -> Repository:
        if not FULL_NAME.fullmatch(full_name) or ".." in full_name:
            raise GitHubError("Enter a repository as owner/name.")
        found = repository(self._json(f"/repos/{full_name}").data)
        if not found:
            raise NotFound("This repository is not public.")
        return found

    def readme(self, identity: int) -> str:
        """GitHub-rendered README HTML. The client still sanitizes it."""
        _, body = self._get(
            f"{API}/repositories/{int(identity)}/readme",
            resource="core",
            accept="application/vnd.github.html+json",
            limit=MAX_README,
        )
        return body.decode("utf-8", errors="replace")

    def releases(self, identity: int) -> list[dict[str, Any]]:
        data = self._json(f"/repositories/{int(identity)}/releases", params={"per_page": 10}).data
        result: list[dict[str, Any]] = []
        for value in sequence(data):
            if not isinstance(value, dict):
                continue
            item = cast(dict[str, Any], value)
            tag = _text(item.get("tag_name"), 100)
            if not tag or item.get("draft"):
                continue
            result.append(
                {
                    "tag": tag,
                    "name": _text(item.get("name"), 200) or tag,
                    "published_at": _text(item.get("published_at"), 40),
                    "prerelease": bool(item.get("prerelease")),
                    "url": _web_url(item.get("html_url")),
                    "notes": _text(item.get("body"), 4000),
                }
            )
        return result

    def starred(self, username: str, page: int) -> tuple[list[Repository], bool]:
        if not USERNAME.fullmatch(username):
            raise GitHubError("Enter a GitHub username.")
        reply = self._json(f"/users/{username}/starred", params={"per_page": 100, "page": page})
        found = [repository(item) for item in sequence(reply.data)]
        return [item for item in found if item], reply.has_next

    def avatar(self, owner_id: int) -> tuple[str, bytes] | None:
        """A small owner image from GitHub's avatar host, or ``None``."""
        try:
            with self._factory() as client:
                with client.stream("GET", f"{AVATARS}/u/{int(owner_id)}?s=72&v=4") as response:
                    kind = response.headers.get("content-type", "").split(";")[0]
                    if response.status_code != 200 or kind not in {
                        "image/png",
                        "image/jpeg",
                        "image/gif",
                        "image/webp",
                    }:
                        return None
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_AVATAR:
                            return None
        except httpx.HTTPError:
            return None
        return kind, bytes(body)
