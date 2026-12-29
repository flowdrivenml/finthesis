"""Collect announcements while Studio runs.

Nothing is contacted until collection is turned on. A source that fails waits
longer each time and leaves the others alone.
"""

import json
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
from pydantic import BaseModel

from forge.lab.papers import fetch
from forge.lab.papers import own as download
from forge.shared.errors import FinThesisError
from forge.shared.switched_off import is_off

from . import binance, fred, own, sec
from .keys import Keys
from .models import Found, Item
from .sources import SOURCES, Source, utc
from .store import State, Store

# A longer silence than this many intervals (and at least 15 minutes) is a gap.
MISSED = 3
GAP = 15 * 60
LONGEST_WAIT = 3600
FEED_EVERY = 900
PAGE = 200


class SourceStatus(BaseModel):
    id: str
    name: str
    enabled: bool
    terms: str
    every_seconds: int
    checked_at: str | None
    error: str
    # Waiting for the reader to type a contact address. The address is never sent back.
    needs_contact: bool
    has_contact: bool


class NewsFollow(BaseModel):
    project: str
    market: str


class NewsFeed(BaseModel):
    id: int
    url: str
    name: str
    error: str


class FeedPreview(BaseModel):
    url: str
    title: str
    count: int
    titles: list[str]


class Imported(BaseModel):
    added: int


class KeySource(BaseModel):
    """A source that stays off until the reader adds their own free key."""

    id: str
    name: str
    terms: str
    has_key: bool
    enabled: bool
    checked_at: str | None
    error: str


class NewsOverview(BaseModel):
    collecting: bool
    sources: list[SourceStatus]
    markets: list[str]
    follows: list[NewsFollow]
    feeds: list[NewsFeed]
    keyed: list[KeySource]
    coming: list[fred.NewsRelease]
    notice: str


class NewsPage(BaseModel):
    items: list[Item]
    total: int


class News:
    def __init__(
        self,
        data: Path,
        *,
        sources: tuple[Source, ...] = SOURCES,
        client: Callable[[], httpx.Client] | None = None,
        clock: Callable[[], float] = time.time,
        keys: Keys | None = None,
        lookup: download.Resolve = download.resolve,
        listen: Callable[..., None] = binance.listen,
    ) -> None:
        self.store = Store(data)
        self.sources = tuple(source for source in sources if not is_off(source.id))
        self.clock = clock
        self.keys = keys or Keys()
        self.lookup = lookup
        self._listen = listen
        self._socket: threading.Thread | None = None
        self._client = client or (lambda: httpx.Client(timeout=20))
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._tickers: tuple[float, dict[str, tuple[int, str]]] = (0.0, {})

    # Reading

    def overview(self) -> NewsOverview:
        statuses: list[SourceStatus] = []
        for source in self.sources:
            state = self.store.state(source.id)
            checked = state.succeeded_at
            statuses.append(
                SourceStatus(
                    id=source.id,
                    name=source.name,
                    enabled=self._enabled(source.id),
                    terms=source.terms,
                    every_seconds=source.every,
                    checked_at=utc(datetime.fromtimestamp(checked, UTC)) if checked else None,
                    error=state.error,
                    needs_contact=source.needs_contact and not self._contact(),
                    has_contact=source.needs_contact and bool(self._contact()),
                )
            )
        return NewsOverview(
            collecting=self.collecting(),
            sources=statuses,
            markets=self.store.markets(),
            follows=[NewsFollow(project=p, market=m) for p, m in self.store.follows()],
            feeds=[
                NewsFeed(id=i, url=url, name=name, error=self.store.state(f"feed-{i}").error)
                for i, url, name in self.store.feeds()
            ],
            keyed=[
                self._keyed("fred", "FRED release dates", fred.TERMS),
                self._keyed("binance", "Binance", "https://www.binance.com/en/terms"),
            ],
            coming=self._coming(),
            notice=fred.NOTICE if self._has_key("fred") else "",
        )

    def page(
        self,
        *,
        source: str = "",
        kind: str = "",
        text: str = "",
        market: str = "",
        project: str = "",
        limit: int = PAGE,
    ) -> NewsPage:
        items = self.store.items(source=source, kind=kind, text=text)
        # What was saved from a source before it was switched off is not shown.
        items = [item for item in items if not is_off(item.source)]
        if market:
            items = [item for item in items if market in item.markets]
        if project:
            # A project shows only the markets it follows.
            mine = {m for p, m in self.store.follows() if p == project}
            items = [item for item in items if mine.intersection(item.markets)]
        return NewsPage(items=items[:limit], total=len(items))

    def _has_key(self, source: str) -> bool:
        keys = self.keys.read()
        names = ("fred",) if source == "fred" else ("binance_key", "binance_secret")
        return all(keys.get(name) for name in names)

    def _keyed(self, source: str, name: str, terms: str) -> KeySource:
        state = self.store.state(source)
        checked = state.succeeded_at
        return KeySource(
            id=source,
            name=name,
            terms=terms,
            has_key=self._has_key(source),
            enabled=self._enabled(source),
            checked_at=utc(datetime.fromtimestamp(checked, UTC)) if checked else None,
            error=state.error,
        )

    def _coming(self) -> list[fred.NewsRelease]:
        if not self._has_key("fred") or not self._enabled("fred"):
            return []
        today = datetime.fromtimestamp(self.clock(), UTC).date().isoformat()
        saved = self.store.text("coming")
        rows = cast("list[dict[str, str]]", json.loads(saved)) if saved else []
        return [fred.NewsRelease.model_validate(r) for r in rows if r["date"] >= today][:12]

    # Keys and own feeds

    def set_keys(self, values: dict[str, str]) -> None:
        self.keys.write(values)
        for source in ("fred", "binance"):
            self.store.note(source, State())
        if not self._has_key("fred"):
            self.store.write("coming", "")
        self._wake.set()

    def preview_feed(self, url: str) -> FeedPreview:
        """Read a feed once so it can be checked before it is saved."""
        with self._client() as client:
            title, found = own.read(download.download(client, url, self.lookup))
        return FeedPreview(
            url=url, title=title, count=len(found), titles=[f.title for f in found[:5]]
        )

    def add_feed(self, url: str, name: str = "") -> None:
        preview = self.preview_feed(url)
        name = " ".join(name.split())[:80] or preview.title or url[:80]
        self.store.add_feed(url, name, own.MAX_FEEDS)
        self._wake.set()

    def remove_feed(self, identity: int) -> None:
        self.store.remove_feed(identity)

    def import_feeds(self, opml: str) -> Imported:
        """Addresses only; each is checked like any other when it is first read."""
        found = own.opml_read(opml.encode())
        before = len(self.store.feeds())
        for url, name in found[: max(0, own.MAX_FEEDS - before)]:
            self.store.add_feed(url, name or url[:80], own.MAX_FEEDS)
        self._wake.set()
        return Imported(added=len(self.store.feeds()) - before)

    def export_feeds(self) -> str:
        return own.opml_write([(url, name) for _, url, name in self.store.feeds()])

    # Changing

    def follow(self, project: str, market: str, following: bool) -> None:
        market = market.strip().upper()
        if not market or not market.replace("-", "").replace("_", "").isalnum():
            raise FinThesisError("Enter a symbol exactly as the exchange writes it.")
        self.store.follow(project, market, following)

    def switch(self, source: str, enabled: bool) -> None:
        if source not in {s.id for s in self.sources} | {"fred", "binance"}:
            raise FinThesisError("Unknown source.")
        self.store.set("source:" + source, enabled)
        self._wake.set()

    def set_contact(self, email: str) -> None:
        email = email.strip()
        if email and not sec.EMAIL.fullmatch(email):
            # The address is not repeated in the message, which may be logged.
            raise FinThesisError("That does not look like an email address.")
        self.store.write("contact", email)
        self.store.note("sec", State())
        self._wake.set()

    def _contact(self) -> str:
        return self.store.text("contact")

    def _enabled(self, source: str) -> bool:
        return self.store.setting("source:" + source, True)

    def collecting(self) -> bool:
        return self.store.setting("collecting", False)

    def collect(self, enabled: bool) -> None:
        self.store.set("collecting", enabled)
        if enabled:
            self.start()
        self._wake.set()

    # Collecting

    def start(self) -> None:
        """Run the background checks if collection has been turned on."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            if not self.collecting():
                return
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        with self._client() as client:
            while not self._stop.is_set():
                if self.collecting():
                    self.poll(client)
                    self._connect()
                self._wake.wait(5)
                self._wake.clear()

    def refresh(self) -> None:
        """Check every enabled source now, unless it asked Studio to wait."""
        with self._client() as client:
            self.poll(client, now=True)

    def _pause(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def poll(self, client: httpx.Client, *, now: bool = False) -> None:
        for source in self.sources:
            if self._stop.is_set() or not self._enabled(source.id):
                continue
            if source.needs_contact and not (self._contact() and self.store.follows()):
                continue
            state = self.store.state(source.id)
            when = self.clock()
            if when < state.retry_at or (not now and when - state.tried_at < source.every):
                continue
            self._check(source, state, client, when)
        if not self._stop.is_set():
            self._poll_feeds(client, now=now)
            self._poll_fred(client, now=now)

    def _due(self, state: State, every: int, when: float, now: bool) -> bool:
        return when >= state.retry_at and (now or when - state.tried_at >= every)

    def _record(
        self, source: str, state: State, every: int, when: float, problem: str, pause: float = 0
    ) -> None:
        """Note how a check went: a failure waits longer each time."""
        if problem:
            failures = state.failures + 1
            wait = max(pause, min(LONGEST_WAIT, every * 2 ** min(failures, 8)))
            self.store.note(
                source,
                State(
                    state.succeeded_at,
                    state.watching_since,
                    when,
                    problem,
                    failures,
                    when + wait,
                ),
            )
            return
        continuous = self._continuous(state, every, when)
        since = state.watching_since if continuous and state.watching_since else when
        gap = (
            (state.succeeded_at, when)
            if state.succeeded_at is not None and not continuous
            else None
        )
        self.store.note(source, State(when, since, when, "", 0, 0.0), gap)

    def _continuous(self, state: State, every: int, when: float) -> bool:
        silent = max(MISSED * every, GAP)
        return state.succeeded_at is not None and when - state.succeeded_at <= silent

    def _window(self, state: State, every: int, when: float) -> tuple[str, str]:
        """``(now, watched since)`` for items about to be stored."""
        since = (
            state.watching_since
            if self._continuous(state, every, when) and state.watching_since
            else when
        )
        return (
            utc(datetime.fromtimestamp(when, UTC)),
            utc(datetime.fromtimestamp(since, UTC)),
        )

    def _poll_feeds(self, client: httpx.Client, *, now: bool) -> None:
        for identity, url, _ in self.store.feeds():
            source = f"feed-{identity}"
            state = self.store.state(source)
            when = self.clock()
            if self._stop.is_set() or not self._due(state, FEED_EVERY, when, now):
                continue
            seen_at, watching = self._window(state, FEED_EVERY, when)
            problem = ""
            try:
                _, found = own.read(download.download(client, url, self.lookup))
                self.store.add(source, found, seen_at=seen_at, watching_since=watching)
            except FinThesisError as error:
                problem = str(error)
            self._record(source, state, FEED_EVERY, when, problem)

    def _poll_fred(self, client: httpx.Client, *, now: bool) -> None:
        if not self._has_key("fred") or not self._enabled("fred"):
            return
        state = self.store.state("fred")
        when = self.clock()
        if not self._due(state, 86_400, when, now):
            return
        today = datetime.fromtimestamp(when, UTC).date().isoformat()
        problem = ""
        try:
            body = fetch.get(
                client,
                fred.URL,
                ["api.stlouisfed.org"],
                fred.params(self.keys.read()["fred"], today),
                sleep=self._pause,
            )
            found = fred.releases(body, today)
            self.store.write("coming", json.dumps([r.model_dump() for r in found]))
        except FinThesisError as error:
            # The messages never carry the address, which holds the key.
            problem = str(error)
        self._record("fred", state, 86_400, when, problem)

    def _connect(self) -> None:
        """Keep one Binance connection while there is a key for it."""
        if self._socket and self._socket.is_alive():
            return
        state = self.store.state("binance")
        if not self._wanted() or self.clock() < state.retry_at:
            return
        self._socket = threading.Thread(target=self._binance, daemon=True)
        self._socket.start()

    def _wanted(self) -> bool:
        return self.collecting() and self._enabled("binance") and self._has_key("binance")

    def _binance(self) -> None:
        keys = self.keys.read()
        state = self.store.state("binance")
        when = self.clock()
        # Nothing sent while disconnected arrives later.
        if state.succeeded_at is not None and when - state.succeeded_at > GAP:
            self.store.gap("binance", state.succeeded_at, when)
        since = utc(datetime.fromtimestamp(when, UTC))
        alive = 0.0

        def receive(item: Found | None) -> None:
            nonlocal alive
            now = self.clock()
            if item:
                seen = utc(datetime.fromtimestamp(now, UTC))
                self.store.add("binance", [item], seen_at=seen, watching_since=since)
            if item or now - alive >= 30:
                alive = now
                self.store.note("binance", State(now, when, now, "", 0, 0.0))

        try:
            self._listen(
                keys["binance_key"],
                keys["binance_secret"],
                receive,
                lambda: self._stop.is_set() or not self._wanted(),
            )
        except Exception:
            # The library's messages can contain the signed address.
            last = self.store.state("binance")
            failures = last.failures + 1
            self.store.note(
                "binance",
                State(
                    last.succeeded_at,
                    None,
                    self.clock(),
                    "Binance refused the key or the connection dropped.",
                    failures,
                    self.clock() + min(LONGEST_WAIT, 30 * 2 ** min(failures, 7)),
                ),
            )

    def _check(self, source: Source, state: State, client: httpx.Client, when: float) -> None:
        silent = max(MISSED * source.every, GAP)
        continuous = state.succeeded_at is not None and when - state.succeeded_at <= silent
        since = state.watching_since if continuous and state.watching_since else when
        seen_at = utc(datetime.fromtimestamp(when, UTC))
        watching = utc(datetime.fromtimestamp(since, UTC))
        problem = ""
        pause = 0.0
        if source.needs_contact:
            try:
                self._filings(source, client, when, seen_at, watching)
            except fetch.ComeBackLater as error:
                problem, pause = str(error), error.seconds
            except FinThesisError as error:
                problem = str(error)
        for url in source.urls:
            headers: dict[str, str] = {}
            try:
                body = fetch.get(
                    client,
                    url,
                    list(source.hosts),
                    dict(source.params) or None,
                    seen=headers,
                    send=self.store.validators(url),
                    sleep=self._pause,
                )
                if body:
                    self.store.add(
                        source.id, source.read(body), seen_at=seen_at, watching_since=watching
                    )
                    self.store.remember(url, headers)
            except fetch.ComeBackLater as error:
                problem, pause = str(error), error.seconds
                break
            except FinThesisError as error:
                problem = str(error)
        if problem:
            failures = state.failures + 1
            wait = max(pause, min(LONGEST_WAIT, source.every * 2 ** min(failures, 8)))
            self.store.note(
                source.id,
                State(
                    state.succeeded_at,
                    state.watching_since,
                    when,
                    problem,
                    failures,
                    when + wait,
                ),
            )
            return
        gap = (
            (state.succeeded_at, when)
            if state.succeeded_at is not None and not continuous
            else None
        )
        self.store.note(source.id, State(when, since, when, "", 0, 0.0), gap)

    def _filings(
        self, source: Source, client: httpx.Client, when: float, seen_at: str, watching: str
    ) -> None:
        agent = sec.agent(self._contact())

        def get(url: str) -> bytes:
            # Well under SEC's ten requests a second.
            self._stop.wait(0.2)
            return fetch.get(client, url, list(source.hosts), agent=agent, sleep=self._pause)

        fetched, known = self._tickers
        if not known or when - fetched > 86_400:
            known = sec.tickers(get(sec.TICKERS))
            self._tickers = (when, known)
        followed = sorted({market for _, market in self.store.follows() if market in known})
        for ticker in followed[: sec.COMPANIES]:
            if self._stop.is_set():
                return
            cik, company = known[ticker]
            found = sec.filings(get(sec.SUBMISSIONS.format(cik)), ticker, cik, company)
            # A company followed today did not have its older filings watched.
            since = self.store.text("sec:" + ticker)
            if not since:
                since = seen_at
                self.store.write("sec:" + ticker, since)
            self.store.add(source.id, found, seen_at=seen_at, watching_since=max(watching, since))
