"""Associate repositories with PyPI distributions only on two-sided evidence.

A matching name proves nothing, and the links on a PyPI project are written by
whoever uploaded it. An association is ``confirmed`` when it is in the maintained
mapping, when PyPI attests that the release was trusted-published from the
repository, or when PyPI links to the repository *and* the repository's README
installs that name. Anything weaker is ``unverified`` and is never offered for
installation.
"""

from __future__ import annotations

import html
import re
import tomllib
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from forge.lab.environments import package_index
from forge.lab.environments.catalogue import normalize_name
from forge.shared.errors import FinThesisError

from .models import Repository

MAPPING = Path(__file__).with_name("packages.toml")
MAX_CANDIDATES = 8
PYTHONS = ("3.12", "3.13", "3.14")
_INSTALL = re.compile(
    r"\b(?:pip3?\s+install|uv\s+add|uv\s+pip\s+install|poetry\s+add)\s+([^\n<;&|`]{1,200})"
)
_BLOCK = re.compile(r"<br\s*/?>|</(?:p|pre|div|li|h[1-6]|td|tr)>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]{0,500}>")
_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,99})")


class Association(BaseModel):
    distribution: str
    status: Literal["confirmed", "unverified"]
    evidence: str
    summary: str | None = None
    latest: str | None = None
    compatible: dict[str, str | None] = Field(default_factory=dict[str, str | None])
    checked: bool = False


@lru_cache(maxsize=1)
def mappings() -> dict[str, tuple[str, ...]]:
    document = tomllib.loads(MAPPING.read_text(encoding="utf-8"))
    return {
        name.casefold(): tuple(normalize_name(item) for item in entry["distributions"])
        for name, entry in document.items()
    }


def mapped(repository: Repository) -> list[Association]:
    return [
        Association(distribution=name, status="confirmed", evidence="Maintained FinThesis mapping")
        for name in mappings().get(repository.full_name.casefold(), ())
    ]


def installed_names(readme_html: str) -> list[str]:
    """Distribution names the README tells a reader to install. Text only; nothing runs."""
    # Blocks end lines; inline highlighting spans inside a command do not.
    text = html.unescape(_TAG.sub("", _BLOCK.sub("\n", readme_html)))
    found: dict[str, None] = {}
    for match in _INSTALL.finditer(text):
        for word in match.group(1).split()[:6]:
            word = word.strip("\"'")
            if word.startswith(("-", ".", "git+", "http")) or "/" in word:
                continue
            name = _NAME.match(word)
            if name:
                found.setdefault(normalize_name(name.group(1)))
    return list(found)[:MAX_CANDIDATES]


def links_to(urls: Iterable[object], names: Sequence[str]) -> bool:
    wanted = {name.casefold() for name in names}
    for value in urls:
        if not isinstance(value, str):
            continue
        try:
            parts = urlsplit(value.strip())
        except ValueError:
            continue
        if (parts.hostname or "").removeprefix("www.") != "github.com":
            continue
        path = parts.path.strip("/").split("/")
        if len(path) >= 2 and f"{path[0]}/{path[1].removesuffix('.git')}".casefold() in wanted:
            return True
    return False


def verify(
    repository: Repository,
    *,
    aliases: Sequence[str],
    readme_html: str,
    catalog: package_index.PackageCatalog,
    offline: bool = False,
) -> list[Association]:
    """Check the few candidate names for one repository against PyPI."""
    names = [repository.full_name, *aliases]
    maintained = [item.distribution for item in mapped(repository)]
    documented = installed_names(readme_html)
    own = normalize_name(repository.name)
    candidates = list(dict.fromkeys([*maintained, own, *documented]))[:MAX_CANDIDATES]
    result: list[Association] = []
    for name in candidates:
        try:
            project = catalog.metadata(name, offline=offline)
        except FinThesisError:
            continue
        if not project.available:
            continue
        info = package_index.mapping(catalog.record(name).get("info"))
        urls: list[object] = [
            *package_index.mapping(info.get("project_urls")).values(),
            info.get("home_page"),
        ]
        linked = links_to(urls, names)
        status: Literal["confirmed", "unverified"] = "confirmed"
        if name in maintained:
            evidence = "Maintained FinThesis mapping"
        else:
            publisher = None if offline else catalog.publisher(name)
            if publisher and publisher.casefold() in {item.casefold() for item in names}:
                evidence = "PyPI attests trusted publishing from this repository"
            elif linked and name in documented:
                evidence = "PyPI links to this repository and its README installs this name"
            elif linked:
                status = "unverified"
                evidence = "PyPI links here, but the README does not confirm this name"
            elif name == own:
                status = "unverified"
                evidence = "Same name only; PyPI does not link to this repository"
            else:
                continue
        compatible = {
            python: catalog.metadata(name, python=python, offline=True).latest_compatible
            for python in PYTHONS
        }
        result.append(
            Association(
                distribution=name,
                status=status,
                evidence=evidence,
                summary=project.summary,
                latest=project.latest_stable or project.latest_version,
                compatible=compatible,
                checked=True,
            )
        )
    return result
