"""Collect announcements while Studio runs.

Nothing is contacted until collection is turned on. A source that fails waits
longer each time and leaves the others alone.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

from forge.lab.papers import fetch
from forge.shared.errors import FinThesisError

from . import sec
from .models import Item
from .sources import SOURCES, Source, utc
from .store import State, Store

# A longer silence than this many intervals (and at least 15 minutes) is a gap.
MISSED = 3
GAP = 15 * 60
LONGEST_WAIT = 3600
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


class Follow(BaseModel):
    project: str
    market: str


class NewsOverview(BaseModel):
    collecting: bool
    sources: list[SourceStatus]
    markets: list[str]
    follows: list[Follow]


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
    ) -> None:
        self.store = Store(data)
        self.sources = sources
        self.clock = clock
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
            follows=[Follow(project=p, market=m) for p, m in self.store.follows()],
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
        if market:
            items = [item for item in items if market in item.markets]
        if project:
            # A project shows only the markets it follows.
            mine = {m for p, m in self.store.follows() if p == project}
            items = [item for item in items if mine.intersection(item.markets)]
        return NewsPage(items=items[:limit], total=len(items))

    # Changing

    def follow(self, project: str, market: str, following: bool) -> None:
        market = market.strip().upper()
        if not market or not market.replace("-", "").replace("_", "").isalnum():
            raise FinThesisError("Enter a symbol exactly as the exchange writes it.")
        self.store.follow(project, market, following)

    def switch(self, source: str, enabled: bool) -> None:
        if source not in {s.id for s in self.sources}:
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
