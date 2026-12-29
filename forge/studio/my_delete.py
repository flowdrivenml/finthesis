"""Delete on My data: first exactly what would go, then the same after a click.

The plan carries a token of everything it was made from. Deleting works out the plan
again and refuses when anything is different, so nothing goes that was not shown.
"""

from __future__ import annotations

import calendar
import hashlib
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from forge.datastore import coverage
from forge.datastore.coverage import Run
from forge.datastore.store import Cut, Dataset, Store, Weighed
from forge.getdata import databento
from forge.shared.errors import FinThesisError
from forge.studio import lab
from forge.studio.my_dataset import One, adapter_folder, is_own, target_of
from forge.studio.my_rows import (
    Held,
    MyDays,
    Pair,
    kind_of,
    market_of,
    pairs,
    source_name,
    used_by,
    users,
)

type Way = Literal["range", "standard", "original", "all"]


class MyDeleteAsk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=5000)
    way: Way
    first: date | None = None
    last: date | None = None


class MyDelete(MyDeleteAsk):
    token: str = Field(min_length=1, max_length=100)


class MyGoing(BaseModel):
    format: Literal["original", "standard"]
    files: int
    # Empty when the files do not say their days.
    days: list[MyDays]


class MyDeletePlan(BaseModel):
    ways: list[Way]
    # Each file holds a whole month, so whole months are chosen.
    months: bool
    going: list[MyGoing]
    bytes: int
    files: int
    # More days go than were asked for, because files are never cut.
    wider: bool
    # The chosen days are everything there is.
    everything: bool
    # What stays, what cannot be undone, in plain sentences.
    notes: list[str]
    projects: list[str]
    # Why it cannot be done now; empty when it can.
    blocked: str
    button: str
    # Empty until there is something to delete.
    token: str


class MyDeleted(BaseModel):
    id: str
    name: str
    done: bool
    message: str
    bytes: int = 0


def _count(number: int, word: str) -> str:
    return f"{number:,} {word}{'' if number == 1 else 's'}"


def title(pair: Pair) -> str:
    dataset = pair.main.dataset
    return f"{market_of(dataset)} {kind_of(dataset)[0].lower()}, {source_name(dataset.source)}"


def _whole_months(held: Held) -> bool:
    """Whether every file holds one or more whole months."""
    for file in held.dataset.latest.files:
        run = coverage.touched(file)
        if not run:
            return False
        first, last = date.fromordinal(run[0]), date.fromordinal(run[1])
        if first.day != 1 or last.day != calendar.monthrange(last.year, last.month)[1]:
            return False
    return True


class Deleting:
    def __init__(self, one: One) -> None:
        self.one = one

    # What is possible

    def ways(self, pair: Pair) -> list[Way]:
        if all(is_own(held.dataset, self.one.root) for held in pair.both):
            return ["all"]
        found: list[Way] = []
        store = self.one.reader.store()
        files = [f for held in pair.both for f in held.dataset.latest.files]
        # The adapters' program keeps its own list of the days it has.
        program = any(self._by_program(store, held.dataset) for held in pair.both)
        if not program and len(files) > 1 and all(coverage.touched(f) for f in files):
            found.append("range")
        if pair.original and pair.standard:
            found.extend(("standard", "original"))
        return [*found, "all"]

    def _by_program(self, store: Store, dataset: Dataset) -> bool:
        raw = dataset.model_copy(update={"kind": "raw"})
        return adapter_folder(store, raw, self.one.root) is not None

    def _cuts(self, pair: Pair, ask: MyDeleteAsk) -> list[Cut]:
        """What goes from each format. Every file the days touch goes whole."""
        if ask.way not in self.ways(pair):
            raise FinThesisError("This cannot be chosen for this data.")
        chosen = [
            held
            for held, way in ((pair.original, "original"), (pair.standard, "standard"))
            if held and ask.way in ("all", "range", way)
        ]
        if ask.way != "range":
            return [Cut(held.dataset.kind, held.dataset.name) for held in chosen]
        if not ask.first or not ask.last or ask.last < ask.first:
            return []
        asked = coverage.run(ask.first, ask.last)
        cuts: list[Cut] = []
        for held in chosen:
            if cut := self._part(held, asked):
                cuts.append(cut)
        return cuts

    def _part(self, held: Held, asked: Run) -> Cut | None:
        dataset = held.dataset
        gone: list[Run] = []
        left: list[Run] = []
        files: set[str] = set()
        for file in dataset.latest.files:
            run = coverage.touched(file)
            assert run
            if run[0] <= asked[1] and run[1] >= asked[0]:
                files.add(file.path)
                gone.append(run)
            else:
                left.append(run)
        if not files:
            return None
        if not left:
            return Cut(dataset.kind, dataset.name)
        noted = coverage.note(
            coverage.noted(dataset, "deleted"),
            coverage.without(gone, left),
            at=str(coverage.today()),
        )
        return Cut(dataset.kind, dataset.name, frozenset(files), tuple(noted))

    # Before the click

    def _pairs(self, ids: list[str]) -> list[Pair]:
        every, _ = self.one.reader.every()
        known = {
            f"{held.dataset.kind}/{held.dataset.name}": pair
            for pair in pairs(every)
            for held in pair.both
        }
        gone = [identity for identity in ids if identity not in known]
        if gone:
            raise FinThesisError("Some of these are no longer on the list. Look again.")
        return list({pair.id: pair for pair in (known[i] for i in ids)}.values())

    def blocked(self, pair: Pair, there: dict[str, str], named: dict[str, list[str]]) -> str:
        """Why this cannot be deleted now: something writes or reads it."""
        busy = self.one.data.busy()
        names = {held.dataset.name for held in pair.both}
        if busy is None or names & busy:
            return "A download is using it. Wait for it, or stop it first."
        ids = {pair.id, *(f"{h.dataset.kind}/{h.dataset.name}" for h in pair.both)}
        if any(work.id in ids for work in self.one.works.running()):
            return "FinThesis is working on it. Wait for that, or stop it first."
        projects = {user.id: user.name for user in used_by(pair, there, named)}
        for server in lab.owned(self.one.context):
            if server.status.state != "stopped" and server.status.project_id in projects:
                name = projects[server.status.project_id]
                return f"A notebook of {name} is open and may be reading it. Close it first."
        return ""

    def plan(self, ask: MyDeleteAsk) -> MyDeletePlan:
        chosen = self._pairs(ask.ids)
        several = len(chosen) > 1
        if several and ask.way != "all":
            raise FinThesisError("Several can only be deleted whole.")
        there, named = users(self.one.context.paths)
        reasons = [(pair, self.blocked(pair, there, named)) for pair in chosen]
        free = [pair for pair, reason in reasons if not reason]
        # Of several, those that are busy stay and the others can go.
        going = free if several and free else chosen
        cuts = {pair.id: self._cuts(pair, ask) for pair in going}
        every = [cut for some in cuts.values() for cut in some]
        store = self.one.reader.store()
        weighed = store.weigh(every) if every else Weighed()
        blocked = next((reason for _, reason in reasons if reason), "") if not free else ""
        notes = self._notes(ask, going, every, weighed)
        if several and free and len(free) < len(chosen):
            notes.insert(0, f"{len(chosen) - len(free)} of them are in use now and stay.")
        parts = self._going(going, every)
        own = bool(every) and not weighed.files and set(weighed.stays.values()) <= {"own"}
        return MyDeletePlan(
            ways=["all"] if several else self.ways(chosen[0]),
            months=not several and all(_whole_months(held) for held in chosen[0].both),
            going=parts,
            bytes=weighed.bytes,
            files=len(weighed.files),
            wider=ask.way == "range" and self._wider(ask, chosen[0], every),
            everything=ask.way == "range"
            and len(every) == len(chosen[0].both)
            and all(cut.files is None for cut in every),
            notes=notes,
            projects=sorted({u.name for pair in going for u in used_by(pair, there, named)}),
            blocked=blocked,
            button="Take off the list" if own else "Delete",
            token=self._token(cuts, weighed) if every and not blocked else "",
        )

    def _token(self, cuts: dict[str, list[Cut]], weighed: Weighed) -> str:
        return hashlib.sha256(f"{sorted(cuts)} {weighed.token}".encode()).hexdigest()

    def _runs(self, held: Held, cut: Cut) -> list[Run]:
        files = held.dataset.latest.files
        return coverage.merged(
            run
            for file in files
            if (cut.files is None or file.path in cut.files) and (run := coverage.touched(file))
        )

    def _going(self, chosen: list[Pair], cuts: list[Cut]) -> list[MyGoing]:
        parts: list[MyGoing] = []
        by_name = {(h.dataset.kind, h.dataset.name): h for pair in chosen for h in pair.both}
        for kind, format in (("raw", "original"), ("canonical", "standard")):
            mine = [cut for cut in cuts if cut.kind == kind]
            if not mine:
                continue
            held = by_name[kind, mine[0].name]
            days = coverage.dates(self._runs(held, mine[0])) if len(mine) == 1 else []
            parts.append(
                MyGoing.model_validate(
                    {
                        "format": format,
                        "files": sum(
                            len(
                                by_name[kind, c.name].dataset.latest.files
                                if c.files is None
                                else c.files
                            )
                            for c in mine
                        ),
                        "days": [{"first": a, "last": b} for a, b in days],
                    }
                )
            )
        return parts

    def _wider(self, ask: MyDeleteAsk, pair: Pair, cuts: list[Cut]) -> bool:
        if not ask.first or not ask.last:
            return False
        asked = coverage.run(ask.first, ask.last)
        held = {(h.dataset.kind, h.dataset.name): h for h in pair.both}
        return any(
            coverage.without(self._runs(held[cut.kind, cut.name], cut), [asked]) for cut in cuts
        )

    def _paid(self, chosen: list[Pair]) -> list[str]:
        """What was paid for, and what getting it again would cost."""
        downloads = self.one.data.downloads
        orders = databento.Orders(
            self.one.context.paths.data_root, downloads.folder, downloads.store
        )
        said: list[str] = []
        for pair in chosen:
            if pair.original and pair.original.dataset.source == "databento":
                name = pair.original.dataset.name
                said.append(orders.said_on_delete(name, coverage.today()))
        return [text for text in dict.fromkeys(said) if text]

    def _notes(
        self, ask: MyDeleteAsk, chosen: list[Pair], cuts: list[Cut], weighed: Weighed
    ) -> list[str]:
        """What stays, and what can be had again."""
        if not cuts:
            return []
        notes: list[str] = []
        stays = list(weighed.stays.values())
        if number := stays.count("own"):
            notes.append(
                f"{_count(number, 'file')} {'is' if number == 1 else 'are'} yours or not from "
                "FinThesis, so FinThesis does not delete them. They stay where they are."
            )
        if number := stays.count("used"):
            notes.append(
                f"{_count(number, 'file')} {'stays' if number == 1 else 'stay'}, because other "
                "data or an older version still uses them."
            )
        if number := stays.count("changed"):
            notes.append(
                f"{_count(number, 'file')} changed since FinThesis saved them, so they stay."
            )
        original = [cut for cut in cuts if cut.kind == "raw"]
        bought = self._paid(chosen) if original else []
        notes.extend(bought)
        if ask.way == "standard":
            pair = chosen[0]
            again = self.one.converter(pair) == "ready"
            notes.append(
                "The original stays. You can convert it again at any time."
                if again
                else "The original stays. The converter for this data isn't ready here, so the "
                "standard format cannot be made again now."
            )
        elif ask.way == "original":
            notes.append(
                "The standard format stays. It cannot be made again without a new download."
            )
        if bought:
            pass
        elif original and weighed.files:
            fetched = [pair for pair in chosen if pair.original and self._again(pair)]
            if len(fetched) == len(chosen):
                notes.append("You can download it again while the source still has it.")
            elif fetched:
                notes.append(
                    f"{len(fetched)} of {len(chosen)} can be downloaded again while the "
                    "source still has them. FinThesis cannot fetch the others."
                )
            else:
                notes.append("FinThesis cannot download it again.")
        elif ask.way == "all" and weighed.files:
            notes.append("FinThesis has no original of it, so it cannot be made again.")
        return notes

    def _again(self, pair: Pair) -> bool:
        assert pair.original
        dataset = pair.original.dataset
        return (
            target_of(dataset) is not None
            or adapter_folder(self.one.reader.store(), dataset, self.one.root) is not None
        )

    # After the click

    def delete(self, body: MyDelete) -> list[MyDeleted]:
        plan = self.plan(MyDeleteAsk(**body.model_dump(exclude={"token"})))
        if plan.blocked:
            raise FinThesisError(plan.blocked)
        if plan.token != body.token:
            raise FinThesisError("Something changed since you looked. Look again.")
        there, named = users(self.one.context.paths)
        results: dict[str, MyDeleted] = {}
        ready: list[tuple[Pair, list[Cut]]] = []
        chosen = self._pairs(body.ids)
        for pair in chosen:
            # Asked again: a download may have started meanwhile.
            if reason := self.blocked(pair, there, named):
                results[pair.id] = _failed(pair, reason)
            else:
                ready.append((pair, self._cuts(pair, body)))
        store = self.one.reader.store()
        try:
            for result in self._together(store, ready):
                results[result.id] = result
        except (FinThesisError, OSError) as error:
            if len(ready) == 1 and self._listed(store, ready[0][1]):
                results[ready[0][0].id] = _failed(ready[0][0], str(error))
            else:
                results |= self._one_by_one(store, ready)
        return [results[pair.id] for pair in chosen if pair.id in results]

    def _together(self, store: Store, ready: list[tuple[Pair, list[Cut]]]) -> list[MyDeleted]:
        cuts = [cut for _, some in ready for cut in some]
        if not cuts:
            return []
        weighed = store.weigh(cuts)
        freed = store.cut(cuts, token=weighed.token)
        left = {path: size for path, (size, _) in weighed.files.items()}
        failed = set(freed.failed)
        results: list[MyDeleted] = []
        for pair, _ in ready:
            paths = {
                store.location(held.dataset, file).resolve()
                for held in pair.both
                for version in held.dataset.versions
                for file in version.files
            }
            bad = len(paths & failed)
            results.append(
                MyDeleted(
                    id=pair.id,
                    name=title(pair),
                    done=not bad,
                    message=f"{_count(bad, 'file')} could not be deleted. "
                    "They are offered again on this page."
                    if bad
                    else "",
                    # A file that two of them share is counted once.
                    bytes=sum(left.pop(path, 0) for path in paths - failed),
                )
            )
        return results

    def _listed(self, store: Store, cuts: list[Cut]) -> bool:
        names = set(store.names())
        return any((cut.kind, cut.name) in names for cut in cuts)

    def _one_by_one(
        self, store: Store, ready: list[tuple[Pair, list[Cut]]]
    ) -> dict[str, MyDeleted]:
        """Something went wrong with one of them; the others still go."""
        results: dict[str, MyDeleted] = {}
        for pair, cuts in ready:
            try:
                if self._listed(store, cuts):
                    (results[pair.id],) = self._together(store, [(pair, cuts)])
                else:
                    results[pair.id] = MyDeleted(
                        id=pair.id, name=title(pair), done=True, message=""
                    )
            except (FinThesisError, OSError) as error:
                results[pair.id] = _failed(pair, str(error))
        # What the first try had already taken off the list still has its files.
        store.clear_leftovers()
        return results


def _failed(pair: Pair, message: str) -> MyDeleted:
    return MyDeleted(id=pair.id, name=title(pair), done=False, message=message)
