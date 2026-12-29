"""Studio adapter for sharing research on GitHub Discussions.

Studio writes a post and opens GitHub's own form. It sends nothing itself and
has no GitHub login: the last button is pressed on GitHub.
"""

import json
import os
import re
import threading
import unicodedata
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.datastore.store import Store
from forge.getdata import use
from forge.lab import projects
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import community_check, my_rows
from forge.studio.community_check import CommunityFinding
from forge.studio.session import shared_directory

SHARED = Path(__file__).with_name("community.json")
_STATE = "community.json"
_POSTS = "community-posts.json"
_LARGEST = 8 * 1024**2
_MOST = 10_000
# GitHub refuses a longer address. The text is then pasted from the copy.
_LONGEST = 6000
# Their rules can forbid passing on what is made from their data.
_RESTRICTED = ("alpaca", "massive", "databento", "kalshi", "deribit")
_writing = threading.Lock()


class CommunityAsk(BaseModel):
    id: str
    label: str
    heading: str
    hint: str


class CommunityKind(BaseModel):
    id: str
    label: str
    category: str
    slug: str
    share: bool
    asks: list[CommunityAsk]


class ListBranch(BaseModel):
    branch: str
    file: str


class Words(BaseModel):
    """community.json: what Studio, the forms and the job on GitHub agree on."""

    repository: str
    published: ListBranch
    hidden_label: str
    topics: list[str]
    kinds: list[CommunityKind]
    rules: list[str]


def words() -> Words:
    return Words.model_validate_json(SHARED.read_bytes())


class CommunityDraft(BaseModel):
    """An unfinished post. It stays on this computer until it is deleted."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["research", "question", "partner"] = "research"
    topic: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=200)
    answers: dict[str, str] = Field(default_factory=dict[str, str], max_length=8)
    code: str = Field(default="", max_length=300)
    # The lines of data the person took out.
    removed: list[str] = Field(default_factory=list[str], max_length=200)


class CommunityRequest(CommunityDraft):
    # The person has read the findings and says the text is fine.
    accepted: bool = False


class CommunityData(BaseModel):
    id: str
    text: str
    source: str


class CommunityShare(BaseModel):
    """What the share window starts with."""

    draft: CommunityDraft | None
    data: list[CommunityData]
    suggested: str
    # One plain line, when a source's rules may forbid charts and tables.
    restricted: str


class CommunitySection(BaseModel):
    heading: str
    text: str


class CommunityPost(BaseModel):
    title: str
    kind: str
    topic: str
    sections: list[CommunitySection]
    findings: list[CommunityFinding]
    # The whole text to copy, and GitHub's form. Empty while something stands in the way.
    text: str = ""
    url: str = ""
    # The address could not hold the text, so GitHub's form starts empty.
    long: bool = False


class CommunityState(BaseModel):
    words: Words
    enabled: bool


class CommunityEntry(BaseModel):
    """One post in the public list. Written by a stranger: only ever shown as text."""

    kind: str
    topic: str
    title: str
    url: str
    author: str
    date: datetime
    replies: int = Field(ge=0, le=1_000_000, strict=True)
    active: datetime


class CommunitySaved(BaseModel):
    """The list as it was last downloaded."""

    fetched: datetime
    posts: list[CommunityEntry]


class CommunityPosts(BaseModel):
    saved: CommunitySaved | None = None


class CommunitySwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class _Kept(BaseModel):
    enabled: bool = True
    drafts: dict[str, CommunityDraft] = Field(default_factory=dict[str, CommunityDraft])


def _kept(context: ApplicationContext) -> _Kept:
    try:
        return _Kept.model_validate_json((shared_directory(context) / _STATE).read_bytes())
    except FileNotFoundError:
        return _Kept()
    except (OSError, ValidationError) as error:
        raise FinThesisError("Your unfinished posts cannot be read. They were not changed.") from (
            error
        )


def _write(context: ApplicationContext, name: str, text: str) -> None:
    folder = shared_directory(context)
    with TemporaryDirectory(dir=folder) as temporary:
        written = Path(temporary) / name
        written.write_text(text, encoding="utf-8")
        os.replace(written, folder / name)


def _keep(context: ApplicationContext, project: str, draft: CommunityDraft | None) -> None:
    with _writing:
        kept = _kept(context)
        if draft:
            kept.drafts[project] = draft
        else:
            kept.drafts.pop(project, None)
        _write(context, _STATE, kept.model_dump_json(indent=2))


def _listing(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _months(first: date, last: date) -> str:
    start, end = f"{first:%B %Y}", f"{last:%B %Y}"
    return start if start == end else f"{start} to {end}"


class _Used(BaseModel):
    """The data of one project, described without names of files or folders."""

    lines: list[CommunityData]
    sources: list[str]
    names: list[str]


def _used(context: ApplicationContext, reader: my_rows.Reader, project: projects.Project) -> _Used:
    every, _ = reader.every()
    there, named = my_rows.users(context.paths)
    groups: dict[tuple[str, str], list[tuple[str, date | None, date | None]]] = {}
    names: set[str] = set(use.listed(project))
    for pair in my_rows.pairs(every):
        if project.id not in [user.id for user in my_rows.used_by(pair, there, named)]:
            continue
        dataset = pair.main.dataset
        names.add(dataset.name)
        # What a person calls their own files may name a file, a client or an account.
        own = dataset.source == my_rows.MINE
        market = "" if own or not dataset.markets else my_rows.market_of(dataset)
        row = my_rows.row(reader.store(), pair, there, named)
        kind = row.kind.lower() if row.kind in _KINDS else "data"
        step = row.step.split(",")[0] if kind == "bars" else ""
        source = "" if own else dataset.source
        groups.setdefault((source, market), []).append(
            (f"{step} {kind}".strip(), row.first, row.last)
        )
    lines: list[CommunityData] = []
    for (source, market), found in sorted(groups.items()):
        parts = [my_rows.source_name(source) if source else "My own data"]
        if market:
            parts.append(market)
        parts.append(_listing(list(dict.fromkeys(kind for kind, _, _ in found))))
        firsts = [first for _, first, _ in found if first]
        lasts = [last for _, _, last in found if last]
        if firsts and lasts:
            parts.append(_months(min(firsts), max(lasts)))
        lines.append(
            CommunityData(
                id=f"{source}|{market}",
                text=", ".join(parts) + ".",
                source=my_rows.source_name(source) if source else "",
            )
        )
    return _Used(
        lines=lines,
        sources=sorted({source for source, _ in groups if source}),
        # The whole name, and its last part when that could not be an ordinary word.
        names=sorted(
            {name for name in names if "/" in name}
            | {
                last
                for name in names
                if len(last := name.rsplit("/", 1)[-1]) > 7 and ("-" in last or "_" in last)
            }
        ),
    )


# Only these words for what the data is. Any other comes from a file or its columns.
_KINDS = {
    "Bars",
    "Trades",
    "Funding",
    "Funding rates",
    "Liquidations",
    "Order book",
    "Mark price",
    "Index price",
    "Open interest",
    "Long/short ratio",
    "Quotes",
    "Option trades",
}

# The first that matches wins, so the narrower topics come first.
_HINTS = (
    ("Funding and liquidations", r"funding|liquidation"),
    ("Order books", r"order ?books?\b|depth"),
    ("Options", r"\boptions?\b"),
    ("Machine learning", r"machine[- ]learning|\bml\b|neural"),
    ("Strategy testing", r"backtest|strateg|moving[- ]average|momentum"),
    ("Risk", r"\brisk|drawdown|volatility"),
    ("Futures", r"\bfutures?\b"),
    ("Stocks", r"\bstocks?\b|equit|\betfs?\b|alpaca"),
    ("Crypto", r"crypto|\bbtc|\beth\b|bitcoin|usdt|perpetual|binance|bybit|okx"),
)


def suggest(*texts: str) -> str:
    """A topic from the name of the project, then from its data. Only a start."""
    for text in texts:
        lowered = re.sub(r"[-_]", " ", text.lower())
        for topic, pattern in _HINTS:
            if re.search(pattern, lowered):
                return topic
    return ""


def share(
    context: ApplicationContext, reader: my_rows.Reader, project: projects.Project
) -> CommunityShare:
    used = _used(context, reader, project)
    restricted = [my_rows.source_name(source) for source in used.sources if source in _RESTRICTED]
    return CommunityShare(
        draft=_kept(context).drafts.get(project.id),
        data=used.lines,
        suggested=suggest(
            f"{project.name} {projects.configuration(project)['project'].get('description', '')}",
            " ".join(line.text for line in used.lines),
        ),
        restricted=(
            f"Charts and tables made from {_listing(restricted)} data can break their rules,"
            " so none is added. Say what came out in your own words."
            if restricted
            else ""
        ),
    )


def _code(link: str) -> str:
    """The address of a GitHub project, or nothing."""
    found = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?", link)
    return f"https://github.com/{found[1]}" if found else ""


def compose(request: CommunityRequest, used: _Used) -> CommunityPost:
    """Exactly what will be sent, what was found in it, and where it goes."""
    shared = words()
    kind = next(kind for kind in shared.kinds if kind.id == request.kind)
    if request.topic not in shared.topics:
        raise FinThesisError("Choose a topic first.")
    title = " ".join(request.title.split())
    answers = {ask.id: request.answers.get(ask.id, "").strip() for ask in kind.asks}
    if not title or not all(answers.values()):
        raise FinThesisError("Fill in every field first.")
    if any(len(answer) > 20_000 for answer in answers.values()):
        raise FinThesisError("A post can hold 20,000 characters in each field.")
    lines = [line for line in used.lines if line.id not in request.removed]
    sources = list(dict.fromkeys(line.source for line in lines if line.source))
    data = " ".join(line.text for line in lines)
    if sources:
        data += f" Get it from {_listing(sources)} with FinThesis."
    link = request.code.strip()
    fields = {"Question": title} | {ask.label: answers[ask.id] for ask in kind.asks}
    findings = community_check.check(fields | {"Your project on GitHub": link}, used.names)
    if link and not _code(link):
        findings.append(
            CommunityFinding(
                field="Your project on GitHub",
                what="an address that is not a GitHub project",
                excerpt="Use https://github.com/name/project",
                blocking=True,
            )
        )
    sections = [CommunitySection(heading=a.heading, text=answers[a.id]) for a in kind.asks]
    if data:
        sections.append(CommunitySection(heading="Data", text=data))
    if code := _code(link):
        sections.append(CommunitySection(heading="Code", text=code))
    post = CommunityPost(
        title=title, kind=kind.label, topic=request.topic, sections=sections, findings=findings
    )
    if any(f.blocking for f in findings) or (findings and not request.accepted):
        return post
    post.text = "\n\n".join(
        [title, f"Topic: {request.topic}"] + [f"### {s.heading}\n\n{s.text}" for s in sections]
    )
    start = {"category": kind.slug, "title": title, "topic": request.topic}
    filled = start | answers | {"data": data, "code": code}
    address = f"https://github.com/{shared.repository}/discussions/new?"
    url = address + urlencode({k: v for k, v in filled.items() if v}, quote_via=quote)
    post.long = len(url) > _LONGEST
    post.url = address + urlencode(start, quote_via=quote) if post.long else url
    return post


def _plain(text: str, limit: int) -> str:
    """Without control characters, or ones that reorder the text around them."""
    return "".join(
        c for c in text if c in "\u200c\u200d" or not unicodedata.category(c).startswith("C")
    )[:limit]


def read_list(content: bytes, shared: Words) -> list[CommunityEntry]:
    """The entries that are what they should be. Any other is left out."""
    try:
        document = json.loads(content)
        if document["version"] != 1 or not isinstance(document["posts"], list):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        raise FinThesisError("The list of posts could not be read.") from None
    address = re.compile(
        rf"https://github\.com/{re.escape(shared.repository)}/discussions/\d{{1,9}}"
    )
    kinds = {kind.id for kind in shared.kinds}
    found: list[CommunityEntry] = []
    items: list[object] = document["posts"]
    for item in items[:_MOST]:
        try:
            entry = CommunityEntry.model_validate(item)
        except ValidationError:
            continue
        entry.title = _plain(entry.title, 200).strip()
        entry.author = _plain(entry.author, 39)
        if (
            not address.fullmatch(entry.url)
            or entry.kind not in kinds
            or entry.topic not in {"", *shared.topics}
            or not entry.title
            or not entry.date.tzinfo
            or not entry.active.tzinfo
        ):
            continue
        found.append(entry)
    return sorted(found, key=lambda entry: entry.active, reverse=True)


def download(shared: Words, transport: httpx.BaseTransport | None = None) -> list[CommunityEntry]:
    """The whole list. The request says nothing about the person or what they study."""
    url = (
        f"https://raw.githubusercontent.com/{shared.repository}/"
        f"{shared.published.branch}/{shared.published.file}"
    )
    content = bytearray()
    try:
        with (
            httpx.Client(timeout=15, follow_redirects=False, transport=transport) as client,
            client.stream("GET", url, headers={"User-Agent": "finthesis-studio"}) as response,
        ):
            if response.status_code == 404:
                raise FinThesisError("There is no list of posts yet.")
            if response.status_code != 200:
                raise FinThesisError("GitHub did not give the list. Try again later.")
            for part in response.iter_bytes():
                content += part
                if len(content) > _LARGEST:
                    raise FinThesisError("The list of posts is too large to read.")
    except httpx.HTTPError:
        raise FinThesisError("GitHub cannot be reached. Check your connection.") from None
    return read_list(bytes(content), shared)


def saved(context: ApplicationContext) -> CommunitySaved | None:
    """A broken or missing copy is the same as none: the next look replaces it."""
    try:
        path = shared_directory(context) / _POSTS
        return CommunitySaved.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        return None


def look(
    context: ApplicationContext, transport: httpx.BaseTransport | None = None
) -> CommunitySaved:
    if not _kept(context).enabled:
        raise FinThesisError("Looking for others is turned off.")
    found = CommunitySaved(fetched=datetime.now(UTC), posts=download(words(), transport))
    with _writing:
        _write(context, _POSTS, found.model_dump_json())
    return found


def switch(context: ApplicationContext, enabled: bool) -> None:
    with _writing:
        kept = _kept(context)
        kept.enabled = enabled
        _write(context, _STATE, kept.model_dump_json(indent=2))


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter(prefix="/community", tags=["community"])
    reader = my_rows.Reader(lambda: Store(context.paths))

    def refuse(error: Exception) -> HTTPException:
        return HTTPException(422, str(error))

    def project(selector: str) -> projects.Project:
        return projects.resolve(context.paths, selector)

    @api.get("")
    def state() -> CommunityState:
        try:
            return CommunityState(words=words(), enabled=_kept(context).enabled)
        except (FinThesisError, OSError, json.JSONDecodeError) as error:
            raise refuse(error) from None

    @api.get("/posts")
    def posts() -> CommunityPosts:
        try:
            return CommunityPosts(saved=saved(context) if _kept(context).enabled else None)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/look")
    def look_now() -> CommunityPosts:
        try:
            return CommunityPosts(saved=look(context))
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/switch", status_code=204)
    def turn(body: CommunitySwitch) -> None:
        try:
            switch(context, body.enabled)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.get("/projects/{selector}")
    def start(selector: str) -> CommunityShare:
        try:
            return share(context, reader, project(selector))
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/projects/{selector}/save", status_code=204)
    def keep(selector: str, draft: CommunityDraft) -> None:
        try:
            _keep(context, project(selector).id, draft)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/projects/{selector}/forget", status_code=204)
    def forget(selector: str) -> None:
        try:
            _keep(context, project(selector).id, None)
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    @api.post("/projects/{selector}/post")
    def read(selector: str, body: CommunityRequest) -> CommunityPost:
        try:
            return compose(body, _used(context, reader, project(selector)))
        except (FinThesisError, OSError) as error:
            raise refuse(error) from None

    return api
