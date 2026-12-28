"""What appeared, disappeared and changed, from the history that is already kept.

Nothing is requested. The first refresh of each part of an exchange is the
starting point: what was there then is not new, and nothing older is known.
"""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

import polars as pl

from forge.instruments import store
from forge.instruments.browse import Snapshot, Wanted, differences, plain
from forge.instruments.model import GONE

Period = Literal["last", "7", "30"]
_LIMIT = 200
_KEY = ["exchange", "section", "symbol"]


@dataclass
class Entry:
    """An instrument, or all options of one coin that expire together."""

    exchange: str
    when: datetime
    name: str
    type: str
    section: str | None = None
    symbol: str | None = None
    status: str | None = None
    # How many options a group holds.
    options: int | None = None


@dataclass
class Change:
    exchange: str
    section: str
    symbol: str
    name: str
    when: datetime
    # The common column, or the exchange's own field.
    column: str
    label: str
    before: str | None
    after: str | None
    # The same, as people read them.
    was: str | None = None
    now: str | None = None


@dataclass
class News:
    # The first refresh of each exchange on show.
    since: dict[str, datetime] = field(default_factory=dict[str, datetime])
    new: list[Entry] = field(default_factory=list[Entry])
    gone: list[Entry] = field(default_factory=list[Entry])
    changed: list[Change] = field(default_factory=list[Change])
    # How many there are, of which only the latest are listed.
    new_total: int = 0
    gone_total: int = 0
    changed_total: int = 0


def _cutoffs(snapshot: Snapshot, period: Period, now: datetime) -> dict[str, datetime]:
    """From when on something counts, for each exchange."""
    if period != "last":
        return dict.fromkeys(snapshot.exchanges, now - timedelta(days=int(period)))
    found: dict[str, datetime] = {}
    for name in snapshot.exchanges:
        updated = store.read_meta(store.path_of(snapshot.data_root, name)).get("updated")
        if updated:
            found[name] = datetime.fromisoformat(str(updated))
    return found


def _entries(snapshot: Snapshot, rows: list[dict[str, object]]) -> list[Entry]:
    """One line each, but one for all options of a coin with the same expiry."""
    single: list[Entry] = []
    groups: dict[tuple[object, ...], Entry] = {}
    for row in rows:
        when = cast("datetime", row["when"])
        if row["type"] != "option":
            single.append(
                Entry(
                    str(row["exchange"]),
                    when,
                    str(row["name"]),
                    str(row["type"]),
                    str(row["section"]),
                    str(row["symbol"]),
                    plain(row["status"]),
                )
            )
            continue
        key = (row["exchange"], row["coin"], row["expires"], row["status"])
        if group := groups.get(key):
            group.options = (group.options or 0) + 1
            group.when = max(group.when, when)
            continue
        expires = cast("datetime | None", row["expires"])
        dated = f" expiring {expires:%-d %b %Y}" if expires else ""
        groups[key] = Entry(
            str(row["exchange"]),
            when,
            f"{row['coin']} options{dated}",
            "option",
            status=plain(row["status"]),
            options=1,
        )
    return sorted([*single, *groups.values()], key=lambda e: (-e.when.timestamp(), e.name))


def whats_new(
    snapshot: Snapshot, wanted: Wanted, period: Period, now: datetime | None = None
) -> News:
    now = now or datetime.now(UTC)
    # Delisted and expired instruments are the point here.
    if wanted.status == "open":
        wanted = replace(wanted, status="any")
    selected = snapshot.select(wanted).rows
    history = snapshot.history
    news = News()
    if not history.height:
        return news
    starts = history.group_by("exchange").agg(pl.col("first_seen").min())
    news.since = {
        name: since
        for name, since in starts.sort("exchange").iter_rows()
        if not wanted.exchange or name == wanted.exchange
    }
    cutoffs = _cutoffs(snapshot, period, now)
    if not selected.height or not cutoffs:
        return news
    cutoff = pl.DataFrame(
        {"exchange": list(cutoffs), "cutoff": list(cutoffs.values())},
        schema={"exchange": pl.String, "cutoff": pl.Datetime("ns", "UTC")},
    )
    # Only instruments that pass the filters, with their name and section's start.
    versions = (
        history.with_columns(start=pl.col("first_seen").min().over("exchange", "section"))
        .join(selected.select(*_KEY, "name"), on=_KEY)
        .join(cutoff, on="exchange")
    )
    current = versions.filter(pl.col("valid_to").is_null())

    appeared = current.filter(
        pl.col("first_seen") > pl.col("start"), pl.col("first_seen") >= pl.col("cutoff")
    ).with_columns(when=pl.col("first_seen"))
    entries = _entries(snapshot, appeared.to_dicts())
    news.new_total, news.new = len(entries), entries[:_LIMIT]

    # Only instruments with more than one version have anything to compare.
    several = versions.filter(pl.len().over(_KEY) > 1).sort(*_KEY, "valid_from")
    went: list[dict[str, object]] = []
    changes: list[Change] = []
    previous: dict[str, object] = {}
    for row in several.iter_rows(named=True):
        old, previous = previous, row
        if any(old.get(name) != row[name] for name in _KEY) or row["valid_from"] < row["cutoff"]:
            continue
        leaving = row["status"] in GONE and old["status"] not in GONE
        if leaving:
            went.append(row | {"when": row["valid_from"]})
        for item in differences(old, row):
            # Leaving has its own list.
            if leaving and item.field == "status":
                continue
            changes.append(
                Change(
                    row["exchange"],
                    row["section"],
                    row["symbol"],
                    row["name"],
                    row["valid_from"],
                    item.field,
                    item.label,
                    item.before,
                    item.after,
                    item.read(old, item.before),
                    item.read(row, item.after),
                )
            )
    entries = _entries(snapshot, went)
    news.gone_total, news.gone = len(entries), entries[:_LIMIT]
    changes.sort(key=lambda c: (-c.when.timestamp(), c.name, c.label))
    news.changed_total, news.changed = len(changes), changes[:_LIMIT]
    return news
