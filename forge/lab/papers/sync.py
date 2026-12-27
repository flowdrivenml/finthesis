"""Refresh every source, keep what is finance research and record why.

Nothing here runs by itself: the first download is asked for.
"""

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

import httpx

from forge.shared.errors import FinThesisError

from . import feeds, merge, topics
from .models import Entry, Match, Paper
from .sources import Source
from .store import Store

DAY = 24 * 3600


@dataclass
class Report:
    """What one refresh did, for the person and for review."""

    received: dict[str, int] = field(default_factory=dict[str, int])
    errors: dict[str, str] = field(default_factory=dict[str, str])
    rejected: list[Paper] = field(default_factory=list[Paper])
    # Each pair that became one record.
    merged: list[tuple[Paper, Paper]] = field(default_factory=list[tuple[Paper, Paper]])
    cancelled: bool = False


def due(store: Store, now: float) -> bool:
    """Whether opening the page may refresh: never before the first request."""
    states = store.states()
    return bool(states) and now - max(state[1] for state in states.values()) >= DAY


def relevant(entry: Entry, followed: Sequence[str]) -> bool:
    """ "For you": followed specializations decide; with none, everything."""
    return not followed or any(match.topic in followed for match in entry.matches)


def refresh(
    store: Store,
    sources: Sequence[Source],
    client: httpx.Client,
    cancel: threading.Event | None = None,
    rules: topics.Rules | None = None,
    now: float | None = None,
    progress: Callable[[int], None] = lambda _: None,
) -> Report:
    rules = rules or topics.load()
    cancel = cancel or threading.Event()
    report = Report()
    stored = store.entries()
    index = merge.Index([entry.paper for entry in stored])
    seen = {link.url: entry.first_seen for entry in stored for link in entry.paper.links}
    before = {link.url: entry for entry in stored for link in entry.paper.links}
    arrived: list[tuple[Source, list[Paper]]] = []
    for done, source in enumerate(sources):
        progress(done)
        if cancel.is_set():
            report.cancelled = True
            break
        when = now if now is not None else time.time()
        last = store.states().get(source.id)
        if source.every_days and last and last[0] and when - last[0] < source.every_days * DAY:
            continue
        try:
            found = source.read(client)
        except (FinThesisError, OSError) as error:
            report.errors[source.id] = str(error)
            store.note(source.id, now=when, error=str(error), received=0)
            continue
        report.received[source.id] = len(found)
        store.note(source.id, now=when, error="", received=len(found))
        arrived.append((source, found))
    # Matching needs the abstract even when the source's terms do not let us keep it.
    matched: dict[str, tuple[str, list[Match]]] = {}
    for source, found in arrived:
        for paper in found:
            reason = topics.finance(rules, paper)
            if not reason:
                report.rejected.append(paper)
                continue
            matches = topics.match(rules, paper)
            paper = paper.model_copy(
                update={"code_links": feeds.code_links(f"{paper.abstract} {paper.comments}")}
            )
            if not source.store_abstracts:
                paper = paper.model_copy(update={"abstract": ""})
            matched[paper.links[0].url] = (reason, matches)
            if joined := index.add(paper):
                if joined.links[0].url != paper.links[0].url:
                    report.merged.append((joined, paper))
    entries: list[Entry] = []
    today = date.fromtimestamp(now if now is not None else time.time())
    for paper in index.papers:
        reason, found_matches = "", dict[str, Match]()
        for link in paper.links:
            old = before.get(link.url)
            fresh = matched.get(link.url)
            why, matches = fresh or ((old.finance, old.matches) if old else ("", []))
            # A paper no longer in any feed follows the current rules, when its
            # abstract was kept to judge it by.
            if not fresh and paper.abstract:
                why, matches = topics.finance(rules, paper) or why, topics.match(rules, paper)
            reason = reason or why
            for match in matches:
                best = found_matches.get(match.topic)
                if not best or match.strength > best.strength:
                    found_matches[match.topic] = match
        ordered = sorted(found_matches.values(), key=lambda match: -match.strength)
        first = next((seen[x.url] for x in paper.links if seen.get(x.url)), today)
        entries.append(Entry(paper=paper, matches=ordered, finance=reason, first_seen=first))
    # A source that failed or was skipped loses nothing: the index began with it all.
    store.replace(entries)
    return report
