"""Search what is stored, remember choices and run a refresh when asked.

Reading and searching never use the network.
"""

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast

import httpx
from pydantic import BaseModel

from forge.shared.errors import FinThesisError

from . import cite, own, sources, sync, topics
from .library import Item, Library, PaperReading, keys
from .models import Entry, PaperLink, PaperStatus
from .store import Store

PAGE = 50

type Tab = Literal["for_you", "classics", "with_code", "reading", "hidden"]
type Sort = Literal["best", "newest", "oldest", "cited"]
type SourceGroup = Literal[
    "", "arxiv", "repec", "nber", "central", "journals", "ssrn", "hf", "feeds"
]


class PaperTopic(BaseModel):
    id: str
    name: str
    followed: bool
    count: int


class PaperSource(BaseModel):
    id: str
    group: str
    name: str
    succeeded_at: float | None
    error: str
    received: int


class PaperSwitch(BaseModel):
    id: str
    name: str
    enabled: bool


class PaperFeed(BaseModel):
    id: int
    url: str
    title: str


class FeedPreview(BaseModel):
    url: str
    title: str
    count: int
    titles: list[str]


class PaperRefresh(BaseModel):
    running: bool
    done: int
    total: int
    cancelled: bool


class PapersOverview(BaseModel):
    # False until the first refresh was asked for.
    downloaded: bool
    papers: int
    updated_at: float | None
    reading: int
    hidden: int
    topics: list[PaperTopic]
    sources: list[PaperSource]
    switches: list[PaperSwitch]
    feeds: list[PaperFeed]
    notices: list[str]
    refresh: PaperRefresh


class PaperCard(BaseModel):
    id: str
    title: str
    authors: list[str]
    day: date | None
    # Whether `day` is when the paper appeared, not when Studio received it.
    dated: bool
    topic: str
    source: str
    code: bool
    # None means not counted, never zero.
    citations: int | None
    classic: bool
    reading: PaperReading | None
    hidden: bool


class PaperResults(BaseModel):
    total: int
    offset: int
    items: list[PaperCard]


class PaperDetail(PaperCard):
    status: PaperStatus
    abstract: str
    links: list[PaperLink]
    subjects: list[str]
    comments: str
    journal: str
    doi: str
    arxiv_id: str
    length: str
    reason: str
    code_links: list[str]
    note: str
    citation: str
    bibtex: str


@dataclass
class _Row:
    entry: Entry
    names: list[str]
    text: str
    day: date | None


def _row(entry: Entry) -> _Row:
    paper = entry.paper
    text = " ".join([paper.title, *paper.authors, paper.abstract]).casefold()
    return _Row(entry, keys(paper), text, paper.published or entry.first_seen)


def _folder(variable: str, fallback: str) -> Path:
    configured = os.environ.get(variable)
    base = Path(configured).expanduser() if configured else Path.home() / fallback
    return base / "finthesis" / "papers"


class Papers:
    def __init__(
        self,
        followed: Callable[[], list[str]],
        data: Path | None = None,
        cache: Path | None = None,
        feeds: Callable[[Path], list[sources.Source]] = sources.builtin,
        client: Callable[[], httpx.Client] = lambda: httpx.Client(timeout=90),
        lookup: own.Resolve = own.resolve,
    ) -> None:
        self._client = client
        self.lookup = lookup
        self.followed = followed
        self.data = data or _folder("XDG_DATA_HOME", ".local/share")
        self.store = Store(cache or _folder("XDG_CACHE_HOME", ".cache"))
        self.library = Library(self.data)
        self._feeds = feeds
        self._lock = threading.Lock()
        self._loaded: tuple[tuple[int, int], list[_Row]] | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._done = 0
        self._cancelled = False

    # Reading

    def _cached(self) -> list[_Row]:
        with self._lock:
            generation = self.store.generation()
            if not self._loaded or self._loaded[0] != generation:
                self._loaded = (generation, [_row(entry) for entry in self.store.entries()])
            return self._loaded[1]

    def _all(self) -> list[tuple[_Row, Item | None]]:
        """Downloaded papers with what the library remembers, plus saved ones it alone has."""
        kept = self.library.items()
        by_key = {name: item for names, item in kept for name in names}
        used: set[int] = set()
        rows: list[tuple[_Row, Item | None]] = []
        for row in self._cached():
            item = next((by_key[name] for name in row.names if name in by_key), None)
            if item:
                used.add(id(item))
            rows.append((row, item))
        rows += [(_row(item.entry), item) for _, item in kept if id(item) not in used]
        return rows

    def _switched(self) -> Callable[[Entry], bool]:
        """Whether any source of a paper is still switched on."""
        switches = self.library.switches()
        kept = {f"feed-{identity}" for identity, _, _ in self.library.feeds()}

        def on(entry: Entry) -> bool:
            return any(
                switches.get(sources.group(s), sources.group(s) not in sources.OFF_AT_FIRST)
                and (not s.startswith("feed-") or s in kept)
                for s in entry.paper.sources
            )

        return on

    def _find(self, identity: str) -> tuple[_Row, Item | None]:
        for row, item in self._all():
            if identity in row.names:
                return row, item
        raise FinThesisError("That paper is no longer here.")

    def _card(
        self, row: _Row, item: Item | None, rules: topics.Rules, followed: list[str]
    ) -> PaperCard:
        entry, paper = row.entry, row.entry.paper
        chosen = next(
            (m for m in entry.matches if m.topic in followed),
            entry.matches[0] if entry.matches else None,
        )
        return PaperCard(
            id=row.names[0],
            title=paper.title,
            authors=paper.authors,
            day=row.day,
            dated=paper.published is not None,
            topic=rules.name(chosen.topic) if chosen else "",
            source=sources.group(paper.sources[0]),
            code=bool(paper.code_links),
            citations=paper.citations,
            classic=paper.classic,
            reading=item.reading if item else None,  # pyright: ignore[reportArgumentType]
            hidden=bool(item and item.hidden),
        )

    def search(
        self,
        tab: Tab = "for_you",
        q: str = "",
        source: SourceGroup = "",
        topic: str = "",
        sort: Sort = "best",
        offset: int = 0,
    ) -> PaperResults:
        followed = self.followed()
        words = q.casefold().split()
        found: list[tuple[int, date, str, _Row, Item | None]] = []
        switched = self._switched()
        if tab == "classics" and sort == "best":
            sort = "cited"
        for row, item in self._all():
            entry = row.entry
            hidden = bool(item and item.hidden)
            if (tab == "hidden") != hidden:
                continue
            # Saved papers stay even when their source is switched off.
            if tab != "reading" and not switched(entry):
                continue
            if tab == "for_you" and (entry.paper.classic or not sync.relevant(entry, followed)):
                continue
            if tab == "classics" and not entry.paper.classic:
                continue
            if tab == "with_code" and not entry.paper.code_links:
                continue
            if tab == "reading" and not (item and item.reading):
                continue
            if source and source not in {sources.group(s) for s in entry.paper.sources}:
                continue
            if topic and all(m.topic != topic for m in entry.matches):
                continue
            if not all(word in row.text for word in words):
                continue
            wanted = {topic} if topic else set(followed)
            strength = max(
                (m.strength for m in entry.matches if not wanted or m.topic in wanted), default=0
            )
            found.append((strength, row.day or date.min, row.names[0], row, item))
        if sort == "cited":
            # Counted papers first; the rest by date, never treated as zero.
            found.sort(
                key=lambda x: (
                    x[3].entry.paper.citations is not None,
                    x[3].entry.paper.citations or 0,
                    x[1],
                    x[2],
                ),
                reverse=True,
            )
        elif sort == "best":
            found.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        else:
            found.sort(key=lambda x: (x[1], x[2]), reverse=sort == "newest")
        rules = topics.load()
        return PaperResults(
            total=len(found),
            offset=offset,
            items=[self._card(x[3], x[4], rules, followed) for x in found[offset : offset + PAGE]],
        )

    def detail(self, identity: str) -> PaperDetail:
        row, item = self._find(identity)
        entry, paper = row.entry, row.entry.paper
        rules = topics.load()
        followed = self.followed()
        mine = [rules.name(m.topic) for m in entry.matches if m.topic in followed]
        if mine:
            reason = "You follow " + " and ".join(mine[:3])
        elif entry.matches:
            reason = f"{rules.name(entry.matches[0].topic)}: {entry.matches[0].reason}"
        else:
            reason = f"Finance research: {entry.finance}"
        pages = next(
            (w for w in paper.comments.replace(",", " ").split(".") if " page" in w.lower()), ""
        )
        words = pages.split()
        count = next(
            (words[i - 1] for i, w in enumerate(words) if i and w.lower().startswith("page")), ""
        )
        return PaperDetail(
            **self._card(row, item, rules, followed).model_dump(),
            status=paper.status,
            abstract=paper.abstract,
            links=paper.links,
            subjects=[x for x in paper.subjects if x not in ("journal-finance", "general")],
            comments=paper.comments,
            journal=paper.journal,
            doi=paper.doi,
            arxiv_id=paper.arxiv_id,
            length=f"{count} pages" if count.isdigit() else "Not stated",
            reason=reason,
            code_links=paper.code_links,
            note=item.note if item else "",
            citation=cite.text(paper),
            bibtex=cite.bibtex(paper),
        )

    def change(
        self,
        identity: str,
        reading: PaperReading | Literal["none"] | None = None,
        note: str | None = None,
        hidden: bool | None = None,
    ) -> None:
        row, _ = self._find(identity)
        self.library.change(row.entry, reading=reading, note=note, hidden=hidden)

    def overview(self) -> PapersOverview:
        rules = topics.load()
        followed = self.followed()
        switched = self._switched()
        everything = self._all()
        rows = [
            (row, item)
            for row, item in everything
            if switched(row.entry) or (item and item.reading)
        ]
        counts: dict[str, int] = {}
        for row, item in rows:
            if not (item and item.hidden):
                for match in row.entry.matches:
                    counts[match.topic] = counts.get(match.topic, 0) + 1
        states = self.store.states()
        listed = self._feeds(self.data)
        succeeded = [state[0] for state in states.values() if state[0]]
        values = sources.config()
        return PapersOverview(
            downloaded=bool(states),
            papers=sum(not (item and item.hidden) for _, item in rows),
            updated_at=max(succeeded, default=None),
            reading=sum(bool(item and item.reading and not item.hidden) for _, item in rows),
            hidden=sum(bool(item and item.hidden) for _, item in rows),
            topics=sorted(
                (
                    PaperTopic(
                        id=topic.id,
                        name=rules.name(topic.id),
                        followed=topic.id in followed,
                        count=counts.get(topic.id, 0),
                    )
                    for topic in rules.topic
                ),
                key=lambda t: (-t.followed, -t.count, t.name),
            ),
            sources=[
                PaperSource(
                    id=source.id,
                    group=sources.group(source.id),
                    name=source.name,
                    succeeded_at=states.get(source.id, (None, 0, "", 0))[0],
                    error=states.get(source.id, (None, 0, "", 0))[2],
                    received=states.get(source.id, (None, 0, "", 0))[3],
                )
                for source in listed
            ],
            switches=[
                PaperSwitch(id=key, name=name, enabled=self._enabled(key))
                for key, name in sources.GROUPS.items()
            ],
            feeds=[PaperFeed(id=i, url=u, title=t) for i, u, t in self.library.feeds()],
            notices=[
                str(cast("dict[str, object]", section)["notice"])
                for section in cast("dict[str, object]", values).values()
                if isinstance(section, dict) and "notice" in section
            ],
            refresh=self.refreshing(),
        )

    # Sources

    def _enabled(self, group: str) -> bool:
        return self.library.switches().get(group, group not in sources.OFF_AT_FIRST)

    def switch(self, group: str, enabled: bool) -> None:
        if group not in sources.GROUPS:
            raise FinThesisError("Unknown source.")
        self.library.switch(group, enabled)

    def preview_feed(self, url: str) -> FeedPreview:
        """Read a feed once so it can be checked before it is saved."""
        with self._client() as client:
            title, papers = own.read(own.download(client, url, self.lookup), "feed-0")
        return FeedPreview(
            url=url, title=title, count=len(papers), titles=[p.title for p in papers[:5]]
        )

    def add_feed(self, url: str) -> None:
        self.library.add_feed(url, self.preview_feed(url).title)

    def remove_feed(self, identity: int) -> None:
        self.library.remove_feed(identity)

    def _listed(self) -> list[sources.Source]:
        return [s for s in self._feeds(self.data) if self._enabled(sources.group(s.id))]

    # PaperRefresh

    def refreshing(self) -> PaperRefresh:
        return PaperRefresh(
            running=bool(self._thread and self._thread.is_alive()),
            done=self._done,
            total=len(self._listed()),
            cancelled=self._cancelled,
        )

    def refresh(self, *, automatic: bool = False) -> PaperRefresh:
        """`automatic` is the page being opened: at most daily, never the first time."""
        with self._lock:
            running = self._thread and self._thread.is_alive()
            if not running and (not automatic or sync.due(self.store, time.time())):
                self._cancel = threading.Event()
                self._done, self._cancelled = 0, False
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()
        return self.refreshing()

    def _run(self) -> None:
        def progress(done: int) -> None:
            self._done = done

        with self._client() as client:
            listed = self._listed()
            report = sync.refresh(self.store, listed, client, self._cancel, progress=progress)
        self._cancelled = report.cancelled
        if not report.cancelled:
            self._done = len(listed)

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def shutdown(self) -> None:
        self.cancel()
        self.wait(5)
