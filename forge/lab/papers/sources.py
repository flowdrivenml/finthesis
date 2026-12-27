"""The listed sources and how each is read."""

import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import httpx

from . import feeds, fetch
from .models import Paper

FILE = Path(__file__).with_name("sources.toml")


@cache
def config() -> dict[str, dict[str, object]]:
    return tomllib.loads(FILE.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    # Makes the requests and returns what they held.
    read: Callable[[httpx.Client], list[Paper]]
    store_abstracts: bool = True


def builtin(state: Path, sleep: Callable[[float], None] = time.sleep) -> list[Source]:
    """`state` holds the arXiv pacing lock, shared by every process of this user."""
    values = config()
    arxiv, nep, nber = values["arxiv"], values["nep"], values["nber"]

    def read_arxiv(client: httpx.Client) -> list[Paper]:
        endpoint = str(arxiv["endpoint"])
        host = str(urlsplit(endpoint).hostname)
        found: list[Paper] = []
        for query in arxiv["queries"]:  # pyright: ignore[reportGeneralTypeIssues, reportUnknownVariableType]
            params = {
                "search_query": str(query["search"]),  # pyright: ignore[reportUnknownArgumentType]
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "start": "0",
                "max_results": str(query["max_results"]),  # pyright: ignore[reportUnknownArgumentType]
            }
            with fetch.paced(state, float(str(arxiv["interval_seconds"])), sleep):
                found += feeds.arxiv(fetch.get(client, endpoint, [host], params, sleep))
        return found

    def nep_list(code: str) -> Callable[[httpx.Client], list[Paper]]:
        url = str(nep["feed"]).format(list=code)
        hosts = cast("list[str]", nep["hosts"])
        return lambda client: feeds.nep(fetch.get(client, url, hosts, sleep=sleep), code)

    def read_nber(client: httpx.Client) -> list[Paper]:
        hosts = cast("list[str]", nber["hosts"])
        return feeds.nber(fetch.get(client, str(nber["feed"]), hosts, sleep=sleep))

    lists: dict[str, str] = nep["lists"]  # pyright: ignore[reportAssignmentType]
    return [
        Source("arxiv", str(arxiv["name"]), read_arxiv),
        *(Source(code, f"RePEc: {name}", nep_list(code)) for code, name in lists.items()),
        Source("nber", str(nber["name"]), read_nber, bool(nber["store_abstracts"])),
    ]
