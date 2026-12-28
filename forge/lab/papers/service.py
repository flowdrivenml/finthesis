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

from . import cite, links, own, sources, sync, topics
from .library import Item, Library, PaperReading, keys
from .models import Entry, Paper, PaperLink, PaperStatus
from .store import Store

PAGE = 50

type Tab = Literal["for_you", "classics", "with_code", "following", "reading", "hidden"]
type FollowKind = Literal["author", "search"]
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


class PaperFollow(BaseModel):
    id: int
    kind: FollowKind
    value: str
    total: int
    # Matching papers that were not there at the last visit.
    new: int


class PaperCode(BaseModel):
    name: str
    url: str
    # Every piece of evidence for the link.
    how: list[str]
    # Set when Discover already knows the repository.
    repository: int | None


class RepositoryPaper(BaseModel):
    id: str
    title: str
    authors: list[str]
    how: list[str]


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
    follows: list[PaperFollow]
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
    code: bool
    repositories: list[PaperCode]
    note: str
    citation: str
    bibtex: str


@dataclass
class _Evidence:
    mentions: dict[str, set[str]]
    # Repositories Discover holds, by lower-case name.
    known: dict[str, int]
    hidden: set[str]


@dataclass
class _Row:
    entry: Entry
    names: list[str]
    text: str
    day: date | None
    # The authors, spelled one way, for following.
    people: frozenset[str]


def _row(entry: Entry) -> _Row:
    paper = entry.paper
    text = " ".join([paper.title, *paper.authors, paper.abstract]).casefold()
    people = frozenset(_person(name) for name in paper.authors)
    return _Row(entry, keys(paper), text, paper.published or entry.first_seen, people)


def _person(name: str) -> str:
    """ "Surname, Given" and "Given Surname" as one spelling."""
    surname, comma, given = name.partition(",")
    return " ".join((f"{given} {surname}" if comma else name).casefold().split())


def _follows(row: _Row, kind: str, value: str) -> bool:
    if kind == "author":
        return _person(value) in row.people
    return all(word in row.text for word in value.casefold().split())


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
        repositories: Callable[[], list[tuple[int, str, str]]] = list,
        hidden_repositories: Callable[[], set[str]] = set,
    ) -> None:
        self.repositories = repositories
        self.hidden_repositories = hidden_repositories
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
            code=bool(paper.code_links or paper.listed_code),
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
        follow: int = 0,
    ) -> PaperResults:
        followed = self.followed()
        words = q.casefold().split()
        found: list[tuple[int, date, str, _Row, Item | None]] = []
        switched = self._switched()
        if tab == "classics" and sort == "best":
            sort = "cited"
        follows = [
            (kind, value)
            for identity, kind, value, _ in self.library.follows()
            if tab == "following" and follow in (0, identity)
        ]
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
            if tab == "following" and not any(_follows(row, k, v) for k, v in follows):
                continue
            if tab == "with_code" and not (entry.paper.code_links or entry.paper.listed_code):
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
            repositories=self._code(paper, self._evidence()),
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
            follows=[follow for follow, _ in self._follows()],
            notices=[
                str(cast("dict[str, object]", section)["notice"])
                for section in cast("dict[str, object]", values).values()
                if isinstance(section, dict) and "notice" in section
            ],
            refresh=self.refreshing(),
        )

    # Code

    def _evidence(self) -> _Evidence:
        """What Discover holds locally, read once per question."""
        repositories = self.repositories()
        return _Evidence(
            mentions=links.index((name, text) for _, name, text in repositories),
            known={name.casefold(): identity for identity, name, _ in repositories},
            hidden=self.hidden_repositories(),
        )

    def _code(self, paper: Paper, evidence: _Evidence) -> list[PaperCode]:
        """Each repository once, with every way it is linked. Hidden ones are left out."""
        found: dict[str, tuple[str, list[str]]] = {}

        def add(name: str, how: str) -> None:
            if name.casefold() not in evidence.hidden:
                entry = found.setdefault(name.casefold(), (name, []))
                if how not in entry[1]:
                    entry[1].append(how)

        for url in paper.code_links:
            add(
                url.removeprefix("https://github.com/"),
                "linked in the paper’s abstract or comments",
            )
        for url in paper.listed_code:
            add(url.removeprefix("https://github.com/"), "named in the source’s record")
        for identifier in links.names(paper):
            kind, _, value = identifier.partition(":")
            label = "arXiv id" if kind == "arxiv" else "DOI"
            for name in sorted(evidence.mentions.get(identifier, ())):
                add(name, f"the repository’s text names this {label}, {value}")
        return [
            PaperCode(
                name=name,
                url=f"https://github.com/{name}",
                how=how,
                repository=evidence.known.get(key),
            )
            for key, (name, how) in found.items()
        ]

    def for_repository(self, identity: int) -> list[RepositoryPaper]:
        """Papers linked to a repository by the same evidence."""
        evidence = self._evidence()
        name = next((n for n, i in evidence.known.items() if i == identity), None)
        if name is None:
            return []
        switched = self._switched()
        found: list[RepositoryPaper] = []
        for row, item in self._all():
            paper = row.entry.paper
            if (item and item.hidden) or not (switched(row.entry) or (item and item.reading)):
                continue
            found += [
                RepositoryPaper(
                    id=row.names[0], title=paper.title, authors=paper.authors, how=code.how
                )
                for code in self._code(paper, evidence)
                if code.name.casefold() == name
            ]
        return found[:PAGE]

    # Following authors and searches

    def _follows(self) -> list[tuple[PaperFollow, list[str]]]:
        """Each follow with the ids it matches now."""
        follows = self.library.follows()
        if not follows:
            return []
        switched = self._switched()
        rows = [
            row for row, item in self._all() if switched(row.entry) and not (item and item.hidden)
        ]
        found: list[tuple[PaperFollow, list[str]]] = []
        for identity, kind, value, seen in follows:
            matches = [row for row in rows if _follows(row, kind, value)]
            found.append(
                (
                    PaperFollow(
                        id=identity,
                        kind=cast("FollowKind", kind),
                        value=value,
                        total=len(matches),
                        new=sum(not seen.intersection(row.names) for row in matches),
                    ),
                    [row.names[0] for row in matches],
                )
            )
        return found

    def follow(self, kind: FollowKind, value: str) -> None:
        value = " ".join(value.split())[:200]
        if not value:
            raise FinThesisError("Enter a name or a search.")
        now = [row.names[0] for row, _ in self._all() if _follows(row, kind, value)]
        self.library.add_follow(kind, value, now)

    def seen(self, identity: int) -> None:
        for follow, ids in self._follows():
            if follow.id == identity:
                self.library.saw(identity, ids)

    def unfollow(self, identity: int) -> None:
        self.library.remove_follow(identity)

    def locate(self, wanted: list[tuple[str, str]]) -> list[str]:
        """The identity of each (DOI, title) already here, or "". Reads only local files."""
        by_doi: dict[str, str] = {}
        by_title: dict[str, str] = {}
        for row, _ in self._all():
            paper = row.entry.paper
            if paper.doi:
                by_doi.setdefault(paper.doi.casefold(), row.names[0])
            by_title.setdefault(paper.title.casefold(), row.names[0])
        return [
            by_doi.get(doi.casefold()) or by_title.get(title.casefold(), "")
            for doi, title in wanted
        ]

    def paper(self, identity: str) -> Paper:
        return self._find(identity)[0].entry.paper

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
