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

from . import feeds, fetch, own, readers
from .library import Library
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
    # Ask no more often than this. 0 means on every refresh.
    every_days: float = 0


GROUPS = {
    "arxiv": "arXiv",
    "repec": "RePEc lists",
    "nber": "NBER",
    "central": "Central banks",
    "journals": "Journals",
    "ssrn": "SSRN",
    "hf": "Hugging Face",
    "feeds": "Your own feeds",
}
OFF_AT_FIRST = {"ssrn", "hf"}


def group(source: str) -> str:
    """Which switch and filter a source belongs to."""
    head = source.split("-")[0]
    return {
        "nep": "repec",
        "fed": "central",
        "bis": "central",
        "journal": "journals",
        "classics": "journals",
        "feed": "feeds",
    }.get(head, head)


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

    fed, bis, hf = values["fed"], values["bis"], values["hf"]
    crossref = values["crossref"]

    def plain(
        url: str, section: dict[str, object], parse: Callable[[bytes], list[Paper]]
    ) -> Callable[[httpx.Client], list[Paper]]:
        hosts = cast("list[str]", section["hosts"])
        return lambda client: parse(fetch.get(client, url, hosts, sleep=sleep))

    def ask(client: httpx.Client, path: str, params: dict[str, str]) -> bytes:
        headers: dict[str, str] = {}
        interval = float(str(crossref["interval_seconds"]))
        with fetch.paced(state, interval, sleep, "crossref"):
            body = fetch.get(
                client,
                str(crossref["endpoint"]) + path,
                cast("list[str]", crossref["hosts"]),
                params,
                sleep,
                headers,
            )
        # Crossref says how fast it wants to be asked; slow down when that is slower.
        limit = headers.get("x-rate-limit-limit", "")
        window = headers.get("x-rate-limit-interval", "").removesuffix("s")
        if limit.isdigit() and window.isdigit() and int(limit):
            sleep(max(0.0, min(30.0, int(window) / int(limit) - interval)))
        return body

    fields = "DOI,title,author,published,container-title,is-referenced-by-count"

    def journal(name: str, issn: str, general: bool, *, classic: bool) -> Source:
        identity = f"{'classics' if classic else 'journal'}-{issn}"

        def read(client: httpx.Client) -> list[Paper]:
            rows = int(str(crossref["classics" if classic else "recent"]))
            params = {
                "rows": str(rows * 4 if classic and general else rows),
                "sort": "is-referenced-by-count" if classic else "published",
                "order": "desc",
                "filter": "type:journal-article",
                "select": fields,
            }
            body = ask(client, f"/journals/{issn}/works", params)
            found = readers.crossref(body, identity, journal=name, classic=classic)
            # A general journal's articles are kept only with market words.
            subject = "general" if general else "journal-finance"
            return [p.model_copy(update={"subjects": [subject]}) for p in found]

        label = f"{name} (most cited)" if classic else name
        every = float(str(crossref["classics_every_days"])) if classic else 0
        return Source(identity, label, read, False, every)

    def read_ssrn(client: httpx.Client) -> list[Paper]:
        params = {
            "filter": "prefix:10.2139",
            "query.bibliographic": str(crossref["ssrn_terms"]),
            "sort": "created",
            "order": "desc",
            "rows": "100",
            "select": fields,
        }
        params["select"] = fields + ",created"
        return readers.crossref(ask(client, "/works", params), "ssrn")

    def own_feed(identity: int, url: str) -> Callable[[httpx.Client], list[Paper]]:
        return lambda client: own.read(own.download(client, url), f"feed-{identity}")[1]

    journals = cast("list[dict[str, object]]", crossref["journals"])
    lists: dict[str, str] = nep["lists"]  # pyright: ignore[reportAssignmentType]
    banks = cast("dict[str, str]", fed["feeds"])
    return [
        Source("arxiv", str(arxiv["name"]), read_arxiv),
        *(Source(code, f"RePEc: {name}", nep_list(code)) for code, name in lists.items()),
        *(
            Source(
                code,
                f"{fed['name']}: {code.removeprefix('fed-').upper()}",
                plain(url, fed, lambda body, code=code: readers.fed(body, code)),
            )
            for code, url in banks.items()
        ),
        Source("bis", str(bis["name"]), plain(str(bis["feed"]), bis, readers.bis), False),
        *(
            journal(str(j["name"]), str(j["issn"]), bool(j.get("general")), classic=classic)
            for classic in (False, True)
            for j in journals
        ),
        Source("ssrn", "SSRN, through Crossref", read_ssrn, False),
        Source("hf", str(hf["name"]), plain(str(hf["feed"]), hf, readers.huggingface)),
        *(
            Source(f"feed-{identity}", title, own_feed(identity, url))
            for identity, url, title in Library(state).feeds()
        ),
        Source("nber", str(nber["name"]), read_nber, bool(nber["store_abstracts"])),
    ]
