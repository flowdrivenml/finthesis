"""Ask OSV whether a Python package name is in its malicious-package data.

Only the package name is sent. A package with no report is not thereby safe, and a
check that fails says so.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Literal, cast

import httpx
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field

URL = "https://api.osv.dev/v1/query"
MAX_BYTES = 4 * 1024 * 1024
MAX_PAGES = 5

State = Literal["blocked", "no-report", "unavailable"]


class Wanted(BaseModel):
    distribution: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
    version: str | None = Field(default=None, max_length=64)


class Checked(BaseModel):
    distribution: str
    state: State
    reports: list[str] = Field(default_factory=list[str])


def client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(10, connect=5), follow_redirects=False)


def _within(version: Version, events: list[dict[str, str]]) -> bool:
    affected = False
    for event in events:
        if "introduced" in event:
            if event["introduced"] == "0" or version >= Version(event["introduced"]):
                affected = True
        elif "fixed" in event and version >= Version(event["fixed"]):
            affected = False
        elif "last_affected" in event and version > Version(event["last_affected"]):
            affected = False
    return affected


def affects(report: dict[str, Any], name: str, version: str | None) -> bool:
    """Whether a report covers this release. Without a release to compare, it does."""
    for entry in cast("list[dict[str, Any]]", report.get("affected") or []):
        package = cast("dict[str, str]", entry.get("package") or {})
        if package.get("ecosystem") != "PyPI":
            continue
        if canonicalize_name(package.get("name", "")) != canonicalize_name(name):
            continue
        versions = cast("list[str]", entry.get("versions") or [])
        ranges = cast("list[dict[str, Any]]", entry.get("ranges") or [])
        if version is None or (not versions and not ranges) or version in versions:
            return True
        try:
            wanted = Version(version)
            if any(_within(wanted, r.get("events") or []) for r in ranges):
                return True
        except InvalidVersion:
            return True
    return False


def _reports(http: httpx.Client, name: str) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"package": {"name": name, "ecosystem": "PyPI"}}
    found: list[dict[str, Any]] = []
    for _ in range(MAX_PAGES):
        response = http.post(URL, json=body)
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            raise ValueError("OSV sent too much.")
        data = cast("dict[str, Any]", response.json())
        found += cast("list[dict[str, Any]]", data.get("vulns") or [])
        if not (token := data.get("next_page_token")):
            return found
        body["page_token"] = token
    raise ValueError("OSV sent too many pages.")


def check(wanted: Sequence[Wanted], factory: Callable[[], httpx.Client] = client) -> list[Checked]:
    result: list[Checked] = []
    with factory() as http:
        for item in wanted:
            name = str(canonicalize_name(item.distribution))
            try:
                bad = [
                    str(r["id"])
                    for r in _reports(http, name)
                    if str(r.get("id", "")).startswith("MAL-")
                    and not r.get("withdrawn")
                    and affects(r, name, item.version)
                ]
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                result.append(Checked(distribution=item.distribution, state="unavailable"))
                continue
            result.append(
                Checked(
                    distribution=item.distribution,
                    state="blocked" if bad else "no-report",
                    reports=[f"https://osv.dev/vulnerability/{i}" for i in bad if i.isascii()],
                )
            )
    return result
