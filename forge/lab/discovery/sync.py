"""Plan and run bounded, resumable catalogue synchronization.

Identical GitHub queries from several categories are requested once. Each query
is committed as it completes and remembers when it succeeded, so an interrupted
or rate-limited run continues where it stopped, and a failure never removes
previously retrieved entries.
"""

from __future__ import annotations

import json
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import accumulate
from typing import Literal, TextIO

from pydantic import BaseModel

from forge.shared.errors import FinThesisError
from forge.shared.ownership import OwnershipConflictError, acquire_file_lock

from .definitions import Category
from .github import GitHub, GitHubError, NotFound, Offline, RateLimited
from .models import Repository
from .store import Store

FRESH_SECONDS = 24 * 3600
FORCED_SECONDS = 10 * 60
METADATA_SECONDS = 3 * 24 * 3600
REQUEST_BUDGET = 220
SIGNED_IN_BUDGET = 450
METADATA_BUDGET = 30
RELEASE_BUDGET = 8
AVATAR_BUDGET = 300
LONGEST_WAIT = 75
EMERGING_STARS = 3
EMERGING_MARK = " created:>="

Mode = Literal["full", "stale", "categories", "metadata"]
State = Literal[
    "idle", "running", "complete", "partial", "cancelled", "rate_limited", "offline", "failed"
]


class SyncStatus(BaseModel):
    state: State = "idle"
    mode: Mode | None = None
    stage: str | None = None
    total: int = 0
    done: int = 0
    failed: int = 0
    discovered: int = 0
    message: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    retry_at: float | None = None
    last_success: float | None = None
    queued: int = 0


@dataclass
class Query:
    text: str
    pages: int = 1


def queries(category: Category) -> list[tuple[str, int, int, bool]]:
    """``(search expression, minimum stars, pages, include forks)`` for one category."""
    expressions: list[str] = []
    topics = category.topics_any or category.topics_all[:1]
    if category.context_topics:
        anchor = topics[0] if topics else None
        expressions += [
            f"topic:{anchor} topic:{context}" if anchor else f"topic:{context}"
            for context in category.context_topics[:6]
        ]
        # The first topic covers every context; the others only the leading two.
        expressions += [
            f"topic:{topic} topic:{context}"
            for topic in topics[1:]
            for context in category.context_topics[:2]
        ]
    else:
        expressions += [f"topic:{topic}" for topic in topics]
    expressions += [f'"{word}" in:name,description' for word in category.keywords_any]
    if len(category.languages) == 1:
        expressions = [f'{value} language:"{category.languages[0]}"' for value in expressions]
    # A named repository is one exact search, with no star floor.
    named = [(f"repo:{name} fork:true", 0, 1, False) for name in category.repositories]
    return named + [
        (value, category.min_stars, category.search_pages, category.include_forks)
        for value in expressions
    ]


@dataclass(frozen=True)
class TradingFirst:
    """General categories are searched only alongside a trading topic."""

    general: frozenset[str] = frozenset()
    topics: tuple[str, ...] = ()
    pages: int = 1
    pair_with: tuple[str, ...] = ()
    min_stars: int = 0


def paired(category: Category, trading: TradingFirst) -> list[tuple[str, int, int, bool]]:
    main = (category.topics_any or category.topics_all)[:1]
    if not main:
        return queries(category)
    language = f' language:"{category.languages[0]}"' if len(category.languages) == 1 else ""
    return [
        (
            f"topic:{main[0]} topic:{context}{language}",
            min(category.min_stars, trading.min_stars),
            category.search_pages,
            category.include_forks,
        )
        for context in trading.pair_with
    ]


def plan(
    categories: Sequence[Category],
    trading: TradingFirst | None = None,
    *,
    everything: bool = False,
    discover: bool = False,
) -> list[Query]:
    """Distinct queries, topics first and interleaved so every category fills early.

    ``trading`` pairs general categories with trading topics; ``everything`` adds their
    unpaired searches back. ``discover`` searches the trading topics themselves.
    """
    enabled = [item for item in categories if item.enabled]
    per_category: list[list[tuple[str, int, int, bool]]] = []
    if trading and discover:
        per_category.append(
            [
                (f"topic:{topic}", trading.min_stars, trading.pages, False)
                for topic in trading.topics
            ]
        )
    for item in enabled:
        if trading and item.id in trading.general:
            found = paired(item, trading)
            per_category.append(found + queries(item) if everything else found)
        else:
            per_category.append(queries(item))
    merged: dict[str, tuple[int, int, bool]] = {}
    for items in per_category:
        for text, stars, pages, forks in items:
            old = merged.get(text, (stars, pages, forks))
            merged[text] = (min(old[0], stars), max(old[1], pages), old[2] or forks)
    order: dict[str, None] = {}
    for phrase in (False, True):
        lists = [[q for q in items if q[0].startswith('"') == phrase] for items in per_category]
        for index in range(max((len(items) for items in lists), default=0)):
            for items in lists:
                if index < len(items):
                    order.setdefault(items[index][0])
    result: list[Query] = []
    for text in order:
        stars, pages, forks = merged[text]
        suffix = (f" stars:>={stars}" if stars else "") + (" fork:true" if forks else "")
        result.append(Query(text + suffix, pages))
    return result


def emerging_since(today: date) -> date:
    """The first day of the previous calendar quarter: three to six months back.

    It moves four times a year, so a search keeps its text and its cache entry.
    """
    quarter = (today.month - 1) // 3
    if quarter:
        return date(today.year, 3 * quarter - 2, 1)
    return date(today.year - 1, 10, 1)


def emerging_queries(topics: Sequence[str], since: date) -> list[Query]:
    return [
        Query(f"topic:{topic}{EMERGING_MARK}{since.isoformat()} stars:>={EMERGING_STARS}")
        for topic in dict.fromkeys(topics)
    ]


class Synchronizer:
    """One background job per process, and per cache folder through a file lock."""

    def __init__(
        self,
        store: Store,
        github: GitHub,
        *,
        classify: Callable[[Sequence[Repository]], None],
        categories: Callable[[], Sequence[Category]],
        active: Callable[[Category], bool] = lambda _: True,
        trading: Callable[[], TradingFirst] = TradingFirst,
        clock: Callable[[], float] = time.time,
        core: Callable[[], Sequence[str]] = tuple,
    ) -> None:
        self.store = store
        self.github = github
        self.classify = classify
        self.categories = categories
        self.active = active
        self.trading = trading
        self.clock = clock
        # Core categories of followed specializations, searched for recent projects.
        self.core = core
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._status: SyncStatus | None = None
        self._busy = False
        self._queue: dict[tuple[Mode, bool], set[str]] = {}

    def status(self) -> SyncStatus:
        saved = SyncStatus.model_validate(self.store.meta("sync") or {})
        if self.thread and self.thread.is_alive() and self._status:
            return self._status.model_copy()
        if saved.state == "running" and not self._held_elsewhere():
            saved.state = "partial"
            saved.message = "The last synchronization was interrupted. Refresh to continue."
        return saved

    def _held_elsewhere(self) -> bool:
        try:
            acquire_file_lock(self.store.cache_folder / "sync.lock").close()
        except OwnershipConflictError:
            return True
        return False

    def start(
        self,
        mode: Mode,
        selected: Sequence[str] = (),
        *,
        tools: bool = False,
        wait: bool = False,
    ) -> SyncStatus:
        with self._lock:
            if self._busy:
                if selected:
                    self._queue.setdefault((mode, tools), set()).update(selected)
                    if self._status:
                        self._status.queued = self._waiting()
                return self.status()
            previous = self.status()
            if mode == "stale" and (
                (previous.last_success is None and not selected)
                or (previous.retry_at or 0) > self.clock()
                or not (
                    self._pending(self._wanted(mode, set(selected), tools), FRESH_SECONDS)
                    or self._pending(self._recent(set(selected)), FRESH_SECONDS)
                )
            ):
                return previous
            self.store.cache_folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                lock = acquire_file_lock(self.store.cache_folder / "sync.lock")
            except OwnershipConflictError:
                return self.store_status()
            self.cancel.clear()
            self._status = SyncStatus(
                state="running",
                mode=mode,
                stage="Planning",
                started_at=self.clock(),
                last_success=previous.last_success,
            )
            self._save()

            self._busy = True

            def work() -> None:
                current: tuple[Mode, set[str], bool] | None = (mode, set(selected), tools)
                while current:
                    try:
                        # One refresh keeps the login it started with.
                        with self.github.pinned():
                            self._run(*current)
                    except BaseException:
                        self._next(lock, failed=True)
                        raise
                    current = self._next(lock)

            self.thread = threading.Thread(target=work, name="finthesis-discover", daemon=True)
            self.thread.start()
        if wait:
            self.thread.join()
        return self.status()

    def store_status(self) -> SyncStatus:
        return SyncStatus.model_validate(self.store.meta("sync") or {})

    def stop(self) -> None:
        self.cancel.set()

    def _waiting(self) -> int:
        names: set[str] = set()
        for selected in self._queue.values():
            names |= selected
        return len(names)

    def _next(self, lock: TextIO, *, failed: bool = False) -> tuple[Mode, set[str], bool] | None:
        """The next queued request, unless the last run was cut short.

        Ending releases the file lock while holding the thread lock, so a request
        arriving now is either queued before this point or starts a new job.
        """
        with self._lock:
            status = self._status
            assert status
            if failed or not self._queue or status.state not in ("complete", "partial"):
                self._queue.clear()
                if status.queued:
                    status.queued = 0
                    self._save()
                lock.close()
                self._busy = False
                return None
            mode, tools = next(iter(self._queue))
            selected = self._queue.pop((mode, tools))
            self._status = SyncStatus(
                state="running",
                mode=mode,
                stage="Planning",
                started_at=self.clock(),
                last_success=status.last_success,
                queued=self._waiting(),
            )
            self._save()
            return mode, selected, tools

    def _wanted(self, mode: Mode, selected: set[str], tools: bool) -> list[Query]:
        """Naming a category searches it; otherwise only active categories are searched.

        Unpaired general searches run for tool readers or an explicit category refresh.
        """
        return plan(
            [c for c in self.categories() if (c.id in selected if selected else self.active(c))],
            self.trading(),
            everything=tools or mode == "categories",
            discover=not selected,
        )

    def _recent(self, selected: set[str]) -> list[Query]:
        """Searches for new projects, only for what the reader follows."""
        core = set(self.core())
        topics = [
            topic
            for category in self.categories()
            if category.enabled
            and category.id in core
            and (not selected or category.id in selected)
            for topic in (category.topics_any or category.topics_all[:1])
        ]
        since = emerging_since(datetime.fromtimestamp(self.clock(), UTC).date())
        return emerging_queries(topics, since)

    def _pending(self, wanted: Sequence[Query], age: float) -> list[Query]:
        """Queries due for a search: never-run first, then the oldest."""
        with self.store.cache() as db:
            seen = {
                row[0]: (row[1], row[2])
                for row in db.execute("SELECT query, fetched_at, pages FROM query_state")
            }
        due = [
            q
            for q in wanted
            if q.text not in seen
            or self.clock() - seen[q.text][0] >= age
            or seen[q.text][1] < q.pages
        ]
        # A budget cut then resumes fairly.
        due.sort(key=lambda q: seen.get(q.text, (0.0, 0))[0])
        return due

    def _save(self) -> None:
        assert self._status
        self.store.set_meta("sync", self._status.model_dump())

    def _finish(self, state: State, message: str | None = None) -> None:
        status = self._status
        assert status
        status.state, status.message, status.stage = state, message, None
        status.finished_at = self.clock()
        if state in ("complete", "partial") and status.done:
            status.last_success = status.finished_at
        self._save()

    def _run(self, mode: Mode, selected: set[str], tools: bool) -> None:
        status = self._status
        assert status
        try:
            if mode != "metadata" and not self._search(mode, selected, tools):
                return
            self._metadata(mode)
            self._avatars()
            if self.cancel.is_set():
                self._finish("cancelled", "Refresh cancelled. Retrieved entries are kept.")
            elif status.failed:
                self._finish("partial", f"{status.failed} requests failed and will be retried.")
            else:
                self._finish("complete", status.message)
        except RateLimited as exc:
            status.retry_at = exc.retry_at
            self._finish(
                "rate_limited",
                "GitHub's request limit is reached. Retrieved entries are kept; "
                "refresh again to continue.",
            )
        except Offline as exc:
            self._finish("offline", str(exc))
        except (FinThesisError, OSError, ValueError) as exc:
            self._finish("failed", str(exc)[:300])
        except Exception:
            self._finish("failed", "Synchronization stopped unexpectedly.")
            raise

    def _search(self, mode: Mode, selected: set[str], tools: bool) -> bool:
        status = self._status
        assert status
        with self.store.cache() as db:
            seen = {
                row[0]: (row[1], row[2], row[3])
                for row in db.execute("SELECT query, fetched_at, etag, pages FROM query_state")
            }
        age = FORCED_SECONDS if mode == "categories" else FRESH_SECONDS
        # Recent projects come after ordinary searches and share the budget.
        pending = self._pending(self._wanted(mode, selected, tools), age)
        pending += self._pending(self._recent(selected), age)
        self._forget_past()
        remaining = len(pending)
        spent = list(accumulate(q.pages for q in pending))
        budget = SIGNED_IN_BUDGET if self.github.authenticated() else REQUEST_BUDGET
        pending = pending[: bisect_right(spent, budget)]
        status.total = len(pending)
        status.stage = "Searching GitHub"
        self._save()
        consecutive = 0
        for query in pending:
            if self.cancel.is_set():
                self._finish("cancelled", "Refresh cancelled. Retrieved entries are kept.")
                return False
            try:
                previous = seen.get(query.text)
                etag = previous[1] if previous and previous[2] == query.pages else None
                self._query(query, etag)
                status.done += 1
                consecutive = 0
            except (RateLimited, Offline):
                raise
            except GitHubError:
                status.failed += 1
                consecutive += 1
                if consecutive >= 5:
                    self._finish("failed", "GitHub rejected several requests in a row.")
                    return False
            self._save()
        if remaining > len(pending):
            status.message = f"{remaining - len(pending)} searches remain for the next refresh."
        return True

    def _forget_past(self) -> None:
        """Drop the state of searches for an earlier quarter."""
        since = emerging_since(datetime.fromtimestamp(self.clock(), UTC).date())
        with self.store.cache() as db:
            for table in ("query_state", "provenance"):
                db.execute(
                    f"DELETE FROM {table} WHERE instr(query, ?) AND NOT instr(query, ?)",
                    (EMERGING_MARK, EMERGING_MARK + since.isoformat()),
                )

    def _patiently[T](self, call: Callable[[], T]) -> T:
        """Wait out short rate-limit windows; give up on long ones."""
        attempts = 0
        while True:
            try:
                return call()
            except RateLimited as exc:
                wait = exc.retry_at - self.clock() + 1
                attempts += 1
                if wait > LONGEST_WAIT or attempts > 3:
                    raise
                assert self._status
                stage = self._status.stage
                self._status.stage = "Waiting for GitHub's request window"
                self._status.retry_at = exc.retry_at
                self._save()
                if self.cancel.wait(max(0.0, wait)):
                    raise
                self.github.limits.pop(exc.resource, None)
                self._status.stage, self._status.retry_at = stage, None

    def _query(self, query: Query, etag: str | None) -> None:
        collected: list[Repository] = []
        total, incomplete, first_etag = 0, False, etag
        for page in range(1, query.pages + 1):
            result = self._patiently(
                lambda page=page: self.github.search(
                    query.text, page=page, etag=etag if query.pages == 1 else None
                )
            )
            if result.not_modified:
                self._unchanged(query)
                return
            if page == 1:
                total, incomplete, first_etag = result.total, result.incomplete, result.etag
            collected += result.repositories
            if not result.has_next:
                break
        at = self.clock()
        with self.store.cache() as db:
            before = db.execute("SELECT count(*) FROM repository").fetchone()[0]
            self.store.upsert(db, collected, at=at)
            db.execute("DELETE FROM provenance WHERE query=?", (query.text,))
            db.executemany(
                "INSERT OR IGNORE INTO provenance VALUES (?, ?)",
                [(query.text, item.id) for item in collected],
            )
            db.execute(
                "INSERT OR REPLACE INTO query_state VALUES (?, ?, ?, ?, ?, ?, ?)",
                (query.text, at, total, len(collected), int(incomplete), first_etag, query.pages),
            )
            added = db.execute("SELECT count(*) FROM repository").fetchone()[0] - before
            self.store.bump(db)
        assert self._status
        self._status.discovered += added
        self.classify(collected)
        self.store.record_history(collected)

    def _unchanged(self, query: Query) -> None:
        with self.store.cache() as db:
            db.execute(
                "UPDATE query_state SET fetched_at=? WHERE query=?", (self.clock(), query.text)
            )
            rows = db.execute(
                "SELECT r.data FROM provenance p JOIN repository r ON r.id=p.repository_id "
                "WHERE p.query=?",
                (query.text,),
            ).fetchall()
        self.store.record_history([Repository.model_validate_json(row[0]) for row in rows])

    def _metadata(self, mode: Mode) -> None:
        """Refresh by stable identifier what searches did not return, within a budget."""
        status = self._status
        assert status
        status.stage = "Refreshing repository details"
        self._save()
        with self.store.library() as db:
            kept = {row[0] for row in db.execute("SELECT repository_id FROM kept")}
            saved = [row[0] for row in db.execute("SELECT repository_id FROM bookmark")]
        with self.store.cache() as db:
            rows = db.execute(
                "SELECT id FROM repository WHERE fetched_at < ? AND unavailable=0 "
                "ORDER BY fetched_at",
                (self.clock() - METADATA_SECONDS,),
            ).fetchall()
        stale = [row[0] for row in rows]
        if mode == "metadata":
            chosen = sorted(stale, key=lambda i: i not in kept)[: METADATA_BUDGET + 10]
            status.total += len(chosen)
        else:
            chosen = [i for i in stale if i in kept][:METADATA_BUDGET]
        for identity in chosen:
            if self.cancel.is_set():
                return
            try:
                item = self.github.repository(identity)
            except NotFound:
                with self.store.cache() as db:
                    db.execute("UPDATE repository SET unavailable=1 WHERE id=?", (identity,))
                continue
            except (RateLimited, Offline):
                if mode == "metadata":
                    raise
                return
            with self.store.cache() as db:
                self.store.upsert(db, [item], at=self.clock())
                self.store.bump(db)
            self.classify([item])
            self.store.record_history([item])
            status.done += 1
        for identity in saved[:RELEASE_BUDGET]:
            try:
                self.releases(identity)
            except GitHubError:
                return

    def releases(self, identity: int) -> None:
        with self.store.cache() as db:
            row = db.execute(
                "SELECT fetched_at FROM document WHERE repository_id=? AND kind='releases'",
                (identity,),
            ).fetchone()
        if row and self.clock() - row[0] < FRESH_SECONDS:
            return
        releases = self.github.releases(identity)
        published = max((r["published_at"] for r in releases if r["published_at"]), default=None)
        with self.store.cache() as db:
            db.execute(
                "INSERT OR REPLACE INTO document VALUES (?, 'releases', ?, ?)",
                (identity, self.clock(), json.dumps(releases)),
            )
            db.execute("UPDATE repository SET release_at=? WHERE id=?", (published, identity))
            self.store.bump(db)

    def _avatars(self) -> None:
        """Fetch owner images in bulk, so showing a card never calls GitHub."""
        status = self._status
        assert status
        if self.cancel.is_set():
            return
        with self.store.cache() as db:
            owners = [
                row[0]
                for row in db.execute(
                    "SELECT json_extract(data, '$.owner_id') AS owner FROM repository "
                    "WHERE owner NOT IN (SELECT owner_id FROM avatar) AND owner > 0 "
                    "GROUP BY owner ORDER BY max(json_extract(data, '$.stars')) DESC LIMIT ?",
                    (AVATAR_BUDGET,),
                )
            ]
        if not owners:
            return
        status.stage = "Saving owner images"
        self._save()

        def fetch(owner: int) -> tuple[int, tuple[str, bytes] | None]:
            return owner, None if self.cancel.is_set() else self.github.avatar(owner)

        with ThreadPoolExecutor(max_workers=4) as pool:
            images = list(pool.map(fetch, owners))
        with self.store.cache() as db:
            db.executemany(
                "INSERT OR REPLACE INTO avatar VALUES (?, ?, ?)",
                [(owner, image[0], image[1]) for owner, image in images if image],
            )
            self.store.bump(db)
