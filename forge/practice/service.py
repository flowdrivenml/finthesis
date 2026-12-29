"""Practice: today's few questions, answering them, and the map of what is known.

A person answers first. There is no way here to see an answer without giving one
or saying "I don't know", and none to mark anything as known.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
import tomllib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

from fsrs import Card as Memory

from . import anki, cards, inbox, notes, numbers, schedule, states, transfer
from .cards import SUBJECTS, Card
from .errors import PracticeError
from .models import (
    PracticeAnki,
    PracticeAnswer,
    PracticeBroughtBack,
    PracticeCardFields,
    PracticeChoice,
    PracticeExplained,
    PracticeFound,
    PracticeHand,
    PracticeIdea,
    PracticeIdeaFields,
    PracticeIdeas,
    PracticeImported,
    PracticeInbox,
    PracticeItem,
    PracticeMentions,
    PracticeMine,
    PracticeMyCards,
    PracticeNote,
    PracticeNoteFields,
    PracticeNotes,
    PracticeQuestion,
    PracticeReveal,
    PracticeRow,
    PracticeStudied,
    PracticeStudy,
    PracticeSubject,
    PracticeSubjectCard,
    PracticeSubjects,
    PracticeSuggested,
    PracticeToday,
    PracticeUse,
    PracticeWhy,
)
from .states import Rating, State
from .store import Store

SET_SIZE = 5
NEW_A_DAY = 2
PAGE = 200
_OWN = "own-"
_EFFECTIVE = "id NOT IN (SELECT answer FROM undone)"
IN_ANKI = "This card is in Anki now. Take it back to be asked here."


class Moved(PracticeError):
    """The question was answered already, perhaps in another tab."""


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


def _is_formula(text: str) -> bool:
    """LaTeX, as pasted from a paper or a summary."""
    bare = text.strip()
    return len(bare) <= 600 and bool(
        re.search(r"\\[A-Za-z]+|[_^]\{|^\$.*\$$|[A-Za-z]_[A-Za-z0-9]\b.*=", bare, re.DOTALL)
    )


def _bare(formula: str) -> str:
    return re.sub(r"\\[,;!: ]|\\left|\\right|[\s$]", "", formula)


def _now() -> datetime:
    return datetime.now().astimezone()


@dataclass(frozen=True)
class Shown:
    material: dict[str, Any]
    subject: str


@dataclass
class _Idea:
    """An idea as it stands: the shipped one, with what the person wrote over it."""

    id: str
    name: str
    subject: str
    builtin: bool
    also: list[str] = field(default_factory=list[str])
    first: list[str] = field(default_factory=list[str])
    data: dict[str, Any] = field(default_factory=dict[str, Any])
    added: str = ""  # the local day the person saved it, if they did


class _View:
    """Everything read once, inside one transaction."""

    def __init__(self, db: sqlite3.Connection, deck: cards.Deck) -> None:
        self.db, self.deck = db, deck
        self.merges: dict[str, str] = dict(db.execute("SELECT source, target FROM merge"))
        self.ideas: dict[str, _Idea] = {
            i.id: _Idea(i.id, i.name, i.subject, True, list(i.also), list(i.first))
            for i in deck.ideas.values()
        }
        self.removed: set[str] = set()
        self.sent: set[str] = {c for (c,) in db.execute("SELECT card FROM anki")}
        for identity, text, added in db.execute("SELECT id, data, added FROM idea ORDER BY rowid"):
            data: dict[str, Any] = json.loads(text)
            idea = self.ideas.get(identity) or _Idea(identity, "", "math", False)
            idea.data, idea.added = data, added
            for key in ("name", "subject", "also", "first"):
                if key in data:
                    setattr(idea, key, data[key])
            self.ideas[identity] = idea
            if data.get("removed"):
                self.removed.add(identity)

    def resolve(self, identity: str) -> str:
        seen: set[str] = set()
        while identity in self.merges and identity not in seen:
            seen.add(identity)
            identity = self.merges[identity]
        return identity

    def idea(self, identity: str) -> _Idea:
        found = self.ideas.get(self.resolve(identity))
        if not found or found.id in self.removed:
            raise PracticeError("That idea is not here any more.")
        return found

    def card(self, identity: str) -> Card:
        card = self.deck.cards.get(identity)
        if not card and identity.startswith(_OWN):
            idea = self.ideas.get(identity.removeprefix(_OWN))
            if idea and not idea.builtin:
                card = self.own(idea)
        if not card:
            raise PracticeError("That card is not here any more.")
        return card

    def own(self, idea: _Idea) -> Card:
        return Card.model_construct(
            id=_OWN + idea.id,
            idea=idea.id,
            subject=idea.subject,
            kind="say",
            question=idea.data.get("question", ""),
            answer=idea.data.get("words", "") or idea.data.get("piece", ""),
            formula=idea.data.get("formula", ""),
            source=idea.data.get("link", ""),
            source_name=idea.data.get("met", "") or "Where you met it",
        )

    def cards(self) -> list[Card]:
        """Every card that can be asked: the person's own first, then the shipped ones."""
        own = [
            self.own(idea)
            for idea in self.ideas.values()
            if not idea.builtin and idea.id not in self.removed
        ]
        return own + [
            c for c in self.deck.cards.values() if self.resolve(c.idea) not in self.removed
        ]


class Practice:
    def __init__(
        self,
        folder: Path | None = None,
        *,
        clock: Callable[[], datetime] = _now,
        deck: cards.Deck | None = None,
    ) -> None:
        self.store = Store(folder)
        self.clock = clock
        self._deck = deck

    @property
    def deck(self) -> cards.Deck:
        return self._deck or cards.builtin()

    def _today(self) -> date:
        return self.clock().date()

    def _stamp(self) -> str:
        return self.clock().astimezone(UTC).isoformat(timespec="microseconds")

    # Settings

    def _setting(self, db: sqlite3.Connection, key: str, default: str) -> str:
        row = db.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def _set(self, db: sqlite3.Connection, key: str, value: str) -> None:
        db.execute("INSERT OR REPLACE INTO setting VALUES (?, ?)", (key, value))

    def _off(self, db: sqlite3.Connection) -> set[str]:
        return set(json.loads(self._setting(db, "subjects_off", "[]")))

    def setting(self, key: str, default: str) -> str:
        with self.store.open() as db:
            return self._setting(db, key, default)

    def set_setting(self, key: str, value: str) -> None:
        with self.store.open(write=True) as db:
            self._set(db, key, value)

    # Schedule: a saved result of the history, rebuilt whenever it may be stale

    def _replay(self, db: sqlite3.Connection, card: str) -> None:
        rows = db.execute(
            f"SELECT day, rating FROM answer WHERE card=? AND {_EFFECTIVE} ORDER BY day, id",
            (card,),
        )
        memory = schedule.replay((date.fromisoformat(d), r) for d, r in rows)
        if memory:
            db.execute("INSERT OR REPLACE INTO schedule VALUES (?, ?)", (card, memory.to_json()))
        else:
            db.execute("DELETE FROM schedule WHERE card=?", (card,))

    def _memories(self, db: sqlite3.Connection) -> dict[str, Memory]:
        method = version("fsrs")
        if self._setting(db, "method", method) != method:
            db.execute("DELETE FROM schedule")
        self._set(db, "method", method)
        stored = dict(db.execute("SELECT card, memory FROM schedule"))
        for (card,) in db.execute(
            f"SELECT DISTINCT card FROM answer WHERE {_EFFECTIVE}"
        ).fetchall():
            if card not in stored:
                self._replay(db, card)
        return {
            card: Memory.from_json(text)
            for card, text in db.execute("SELECT card, memory FROM schedule")
        }

    def _memory(self, db: sqlite3.Connection, card: str) -> Memory | None:
        row = db.execute("SELECT memory FROM schedule WHERE card=?", (card,)).fetchone()
        return Memory.from_json(row[0]) if row else None

    def _turn(self, db: sqlite3.Connection, card: str) -> int:
        found = db.execute("SELECT COALESCE(MAX(turn) + 1, 0) FROM answer WHERE card=?", (card,))
        return found.fetchone()[0]

    # The question

    def _problem(self, card: Card, turn: int) -> numbers.Problem:
        return numbers.make(card.maker, f"{card.id}:{turn}")

    def _order(self, card: Card, turn: int) -> list[int]:
        order = list(range(len(card.options)))
        random.Random(f"{card.id}:{turn}:order").shuffle(order)
        return order

    def _question(self, view: _View, card: Card) -> PracticeQuestion:
        db = view.db
        turn = self._turn(db, card.id)
        idea = view.idea(card.idea)
        asked = db.execute(
            f"SELECT 1 FROM answer WHERE card=? AND {_EFFECTIVE} LIMIT 1", (card.id,)
        ).fetchone()
        reverse = card.kind == "word" and turn % 2 == 1
        question = card.answer if reverse else card.question
        unit = ""
        if card.kind == "number":
            problem = self._problem(card, turn)
            question, unit = card.question.format(**problem.values), problem.unit
        attempt = db.execute(
            "SELECT response, correct, gave_up FROM attempt WHERE card=? AND turn=?",
            (card.id, turn),
        ).fetchone()
        return PracticeQuestion(
            card=card.id,
            turn=turn,
            idea=idea.id,
            name="" if reverse or (card.kind == "word" and not attempt) else idea.name,
            subject=idea.subject,
            kind=card.kind,
            question=question,
            formula=card.formula,
            parts=list(card.part),
            code=card.code,
            options=[card.options[i] for i in self._order(card, turn)],
            lines=list(card.lines),
            unit=unit,
            reverse=reverse,
            new=not asked,
            reveal=self._reveal(view, card, turn, *attempt) if attempt else None,
        )

    def _reveal(
        self,
        view: _View,
        card: Card,
        turn: int,
        response: str,
        correct: int | None,
        gave_up: int,
    ) -> PracticeReveal:
        answer, right = card.answer, -1
        if card.kind == "number":
            answer = card.answer.format(**self._problem(card, turn).values)
        elif card.kind == "code":
            right = self._order(card, turn).index(card.right)
            answer = card.options[card.right]
        elif card.kind == "mistake":
            right = card.right
        elif card.kind == "word" and turn % 2 == 1:
            answer = card.question
        memory = self._memory(view.db, card.id)
        today = self._today()
        allowed: tuple[Rating, ...] = (
            ("forgot",) if gave_up or correct == 0 else ("forgot", "hard", "knew")
        )
        choices: list[PracticeChoice] = []
        for rating in allowed:
            days = schedule.days_until(memory, rating, today)
            choices.append(
                PracticeChoice(
                    rating=rating, days=days, date=(today + timedelta(days=days)).isoformat()
                )
            )
        return PracticeReveal(
            response=response,
            gave_up=bool(gave_up),
            correct=None if correct is None else bool(correct),
            answer=answer,
            more=card.more,
            right=right,
            source=card.source,
            source_name=card.source_name,
            choices=choices,
        )

    def check(
        self,
        card_id: str,
        turn: int,
        response: str = "",
        *,
        gave_up: bool = False,
        claim: bool = False,
    ) -> PracticeQuestion:
        """Take the person's answer and only then show ours. The first one stands."""
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            card = view.card(card_id)
            if card.id in view.sent:
                raise PracticeError(IN_ANKI)
            if turn != self._turn(db, card.id):
                raise Moved("This question was already answered.")
            if db.execute(
                "SELECT 1 FROM attempt WHERE card=? AND turn=?", (card.id, turn)
            ).fetchone():
                return self._question(view, card)
            response = "" if gave_up else response.strip()[:4000]
            correct: bool | None = None
            if not gave_up:
                if not response:
                    raise PracticeError("Answer first, or choose “I don't know”.")
                if card.kind == "number":
                    problem = self._problem(card, turn)
                    if not numbers.readings(response, problem.unit):
                        raise PracticeError("That is not a number. Try 0.04, 0,04 or 4e-2.")
                    correct = numbers.matches(response, problem.expected, problem.unit)
                elif card.kind in ("code", "mistake"):
                    order = (
                        self._order(card, turn)
                        if card.kind == "code"
                        else list(range(len(card.lines)))
                    )
                    if response not in {str(i) for i in range(len(order))}:
                        raise PracticeError("Choose one of the lines.")
                    correct = order[int(response)] == card.right
            now = self._stamp()
            db.execute(
                "INSERT INTO attempt VALUES (?, ?, ?, ?, ?, ?)",
                (card.id, turn, now, response, correct, gave_up),
            )
            if claim:
                self._event(db, view.resolve(card.idea), "claim", "")
            return self._question(view, card)

    def rate(self, card_id: str, turn: int, rating: Rating) -> None:
        """Forgot, Hard or Knew it. Saved once, however often it is sent."""
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            card = view.card(card_id)
            if turn < self._turn(db, card.id):
                return
            attempt = db.execute(
                "SELECT response, correct, gave_up FROM attempt WHERE card=? AND turn=?",
                (card.id, turn),
            ).fetchone()
            if not attempt:
                raise PracticeError("Answer first.")
            response, correct, gave_up = attempt
            if (gave_up or correct == 0) and rating != "forgot":
                raise PracticeError("A wrong or skipped answer can only be Forgot.")
            db.execute(
                "INSERT INTO answer (card, idea, turn, at, day, response, correct, gave_up, rating)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    card.id,
                    card.idea,
                    turn,
                    self._stamp(),
                    self._today().isoformat(),
                    response,
                    correct,
                    gave_up,
                    rating,
                ),
            )
            self._replay(db, card.id)

    def _last(self, db: sqlite3.Connection) -> tuple[int, str] | None:
        """The last answer, when it is from today and not undone yet."""
        row = db.execute(
            "SELECT id, card, day, id IN (SELECT answer FROM undone) FROM answer "
            "WHERE via='' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row or row[3] or row[2] != self._today().isoformat():
            return None
        return row[0], row[1]

    def undo(self) -> None:
        with self.store.open(write=True) as db:
            if last := self._last(db):
                db.execute("INSERT INTO undone VALUES (?, ?)", (last[0], self._stamp()))
                self._replay(db, last[1])

    # Today

    def _done_today(self, db: sqlite3.Connection) -> dict[str, tuple[Rating, bool]]:
        """Cards answered today, in order: the last rating, and whether it was new."""
        done: dict[str, tuple[Rating, bool]] = {}
        for card, rating, turn in db.execute(
            "SELECT card, rating, turn FROM answer "
            f"WHERE day=? AND via='' AND {_EFFECTIVE} ORDER BY id",
            (self._today().isoformat(),),
        ):
            done[card] = (rating, done[card][1] if card in done else turn == 0)
        return done

    def _build(self, view: _View) -> list[str]:
        """About five: the oldest and weakest first, and at most two new."""
        db, today = view.db, self._today()
        off = self._off(db)
        done = self._done_today(db)
        memories = self._memories(db)
        askable = view.cards()
        taken = {view.resolve(view.card(c).idea) for c in done if self._exists(view, c)}
        due: list[tuple[date, float, int, Card]] = []
        fresh: list[Card] = []
        for number, card in enumerate(askable):
            idea = view.idea(card.idea)
            if idea.subject in off or card.id in done or self._elsewhere(view, card):
                continue
            if memory := memories.get(card.id):
                day = schedule.due_day(memory)
                wrong_clock = memory.last_review is not None and memory.last_review.date() > today
                if day <= today or wrong_clock:
                    due.append((day, schedule.recall(memory, today), number, card))
            elif idea.builtin or idea.added < today.isoformat():
                fresh.append(card)  # an idea saved today is asked from tomorrow
        chosen_due: list[Card] = []
        for *_, card in sorted(due, key=lambda item: item[:3]):
            if view.resolve(card.idea) not in taken:
                taken.add(view.resolve(card.idea))
                chosen_due.append(card)
        claimed = {
            view.resolve(i) for (i,) in db.execute("SELECT idea FROM event WHERE kind='claim'")
        }
        met = [view.idea(c.idea).subject for c in askable if c.id in memories]
        queues: dict[str, list[Card]] = {}
        for card in fresh:
            if not card.id.startswith(_OWN):
                queues.setdefault(view.idea(card.idea).subject, []).append(card)
        order = sorted(queues, key=lambda s: (met.count(s), list(SUBJECTS).index(s)))
        mixed = [
            queues[subject][place]
            for place in range(max(map(len, queues.values()), default=0))
            for subject in order
            if place < len(queues[subject])
        ]
        own = sorted(
            (c for c in fresh if c.id.startswith(_OWN)),
            key=lambda c: view.resolve(c.idea) not in claimed,
        )
        new: list[Card] = []
        room = SET_SIZE - len(done)
        allowed = NEW_A_DAY - sum(is_new for _, is_new in done.values())
        for card in own + mixed:
            if len(new) >= min(allowed, room - min(len(chosen_due), SET_SIZE - 1)):
                break
            if view.resolve(card.idea) not in taken:
                taken.add(view.resolve(card.idea))
                new.append(card)
        picked = [c.id for c in chosen_due[: max(0, room - len(new))] + new]
        return list(done) + picked

    def _elsewhere(self, view: _View, card: Card) -> bool:
        """Paused, or asked in Anki now."""
        if card.id in view.sent:
            return True
        return card.id.startswith(_OWN) and bool(view.ideas[card.idea].data.get("paused"))

    def _exists(self, view: _View, card: str) -> bool:
        try:
            return bool(view.idea(view.card(card).idea))
        except PracticeError:
            return False

    def _plan(self, view: _View) -> list[str]:
        """Settled once a day, so that two tabs agree and finished stays finished."""
        db, day = view.db, self._today().isoformat()
        row = db.execute("SELECT cards FROM plan WHERE day=?", (day,)).fetchone()
        if row:
            planned: list[str] = json.loads(row[0])
        else:
            planned = self._build(view)
            db.execute("INSERT INTO plan VALUES (?, ?)", (day, json.dumps(planned)))
        return [card for card in planned if self._exists(view, card)]

    def today(self) -> PracticeToday:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            done = self._done_today(db)
            items: list[PracticeItem] = []
            current: Card | None = None
            for identity in self._plan(view):
                card = view.card(identity)
                if identity not in done and self._elsewhere(view, card):
                    continue
                idea = view.idea(card.idea)
                rating = done[identity][0] if identity in done else None
                memory = self._memory(db, identity)
                waiting = schedule.due_day(memory) - self._today() if memory and rating else None
                items.append(
                    PracticeItem(
                        card=identity,
                        idea=idea.id,
                        # A word card's name is its answer.
                        name="" if card.kind == "word" and not rating else idea.name,
                        kind=card.kind,
                        done=rating is not None,
                        rating=rating,
                        days=waiting.days if waiting else 0,
                    )
                )
                if not rating and not current:
                    current = card
            day = self._today()
            tasks = tomllib.loads(
                files(__package__).joinpath("byhand.toml").read_text(encoding="utf-8")
            )["tasks"]
            return PracticeToday(
                day=day.isoformat(),
                items=items,
                question=self._question(view, current) if current else None,
                hand=PracticeHand(
                    task=tasks[day.toordinal() % len(tasks)],
                    done=bool(
                        db.execute("SELECT 1 FROM hand WHERE day=?", (day.isoformat(),)).fetchone()
                    ),
                ),
                can_undo=self._last(db) is not None,
            )

    def hand(self, done: bool) -> None:
        with self.store.open(write=True) as db:
            if done:
                db.execute("INSERT OR IGNORE INTO hand VALUES (?)", (self._today().isoformat(),))
            else:
                db.execute("DELETE FROM hand WHERE day=?", (self._today().isoformat(),))

    def waiting(self) -> int:
        """For the sidebar. Someone who never opened Practice has no file, and gets none."""
        if not self.store.exists():
            return 0
        with self.store.open(write=True) as db:
            if self._setting(db, "badge", "on") != "on":
                return 0
            view = _View(db, self.deck)
            done = self._done_today(db)
            return sum(
                card not in done and not self._elsewhere(view, view.card(card))
                for card in self._plan(view)
            )

    def ask(self, *, idea: str = "", card: str = "") -> PracticeQuestion:
        """Ask about one idea or card now, whether or not it is due."""
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            if card:
                if card in view.sent:
                    raise PracticeError(IN_ANKI)
                return self._question(view, view.card(card))
            wanted = view.idea(idea).id
            mine = [c for c in view.cards() if view.resolve(c.idea) == wanted]
            if mine and all(c.id in view.sent for c in mine):
                raise PracticeError(IN_ANKI)
            mine = [c for c in mine if c.id not in view.sent]
            memories = self._memories(db)
            today = self._today()
            # One never asked first, then the one most likely forgotten.
            mine.sort(
                key=lambda c: schedule.recall(memories[c.id], today) if c.id in memories else -1
            )
            if not mine:
                raise PracticeError("This idea has no question.")
            return self._question(view, mine[0])

    # The map

    def _history(
        self, view: _View
    ) -> tuple[dict[str, list[states.Answered]], dict[str, list[str]]]:
        answers: dict[str, list[states.Answered]] = {}
        asked: dict[str, set[str]] = {}
        for card, idea, day, rating, at in view.db.execute(
            f"SELECT card, idea, day, rating, at FROM answer WHERE {_EFFECTIVE} ORDER BY day, id"
        ):
            target = view.resolve(idea)
            answers.setdefault(target, []).append(
                states.Answered(date.fromisoformat(day), cast(Rating, rating), at)
            )
            asked.setdefault(target, set()).add(card)
        return answers, {idea: list(found) for idea, found in asked.items()}

    def _judged(self, view: _View, only: str = "") -> dict[str, states.Judged]:
        """Every idea on the map: asked, saved or claimed. Shipped ones wait off it."""
        db, today = view.db, self._today()
        answers, asked = self._history(view)
        memories = self._memories(db)
        claims: dict[str, list[str]] = {}
        used: set[str] = set()
        for idea, kind, at in db.execute("SELECT idea, kind, at FROM event"):
            target = view.resolve(idea)
            if kind == "claim":
                claims.setdefault(target, []).append(at)
            else:
                used.add(target)
        saved = {i.id for i in view.ideas.values() if i.added}
        on_map = {view.resolve(i) for i in (*answers, *claims, *saved)}
        if only:
            on_map &= {only}
        result: dict[str, states.Judged] = {}
        for identity in on_map:
            if identity not in view.ideas or identity in view.removed:
                continue
            chances = [
                schedule.recall(memories[c], today)
                for c in asked.get(identity, ())
                if c in memories
            ]
            result[identity] = states.judge(
                answers.get(identity, []),
                today=today,
                claims=claims.get(identity, []),
                used=identity in used,
                recall=min(chances, default=None),
            )
        return result

    def _row(self, view: _View, identity: str, judged: dict[str, states.Judged]) -> PracticeRow:
        idea = view.ideas[identity]
        found = judged.get(identity)
        return PracticeRow(
            id=identity,
            name=idea.name,
            subject=idea.subject,
            state=found.state if found else "met",
        )

    def ideas(
        self, *, search: str = "", state: State | None = None, subject: str = "", offset: int = 0
    ) -> PracticeIdeas:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            judged = self._judged(view)
            wanted = search.strip().casefold()
            found: list[str] = []
            merged_names: dict[str, list[str]] = {}
            for source in view.merges:
                if source in view.ideas:
                    merged_names.setdefault(view.resolve(source), []).append(
                        view.ideas[source].name
                    )
            for identity in judged:
                idea = view.ideas[identity]
                if subject and idea.subject != subject:
                    continue
                text = " ".join(
                    [
                        idea.name,
                        *idea.also,
                        *merged_names.get(identity, ()),
                        idea.data.get("words", ""),
                    ]
                )
                if wanted in text.casefold():
                    found.append(identity)
            counts = {name: 0 for name in ("fading", "learning", "known", "used", "met")}
            for identity in found:
                counts[judged[identity].state] += 1
            if state:
                found = [i for i in found if judged[i].state == state]
            found.sort(key=lambda i: (view.ideas[i].name.casefold(), i))
            return PracticeIdeas(
                ideas=[self._row(view, i, judged) for i in found[offset : offset + PAGE]],
                total=len(found),
                counts=counts,
            )

    def idea(self, identity: str) -> PracticeIdea:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            idea = view.idea(identity)
            sources = [s for s in view.merges if view.resolve(s) == idea.id and s in view.ideas]
            ids = [idea.id, *sources]
            marks = ",".join("?" * len(ids))
            first = [view.resolve(i) for i in idea.first]
            first = [i for i in first if i in view.ideas and i not in view.removed and i != idea.id]
            judged = self._judged(view)
            found = judged.get(idea.id) or states.Judged("met", "saved")
            events = db.execute(
                f"SELECT kind, text, day, at FROM event WHERE idea IN ({marks}) ORDER BY id", ids
            ).fetchall()
            answered = db.execute(
                f"SELECT day, rating, at FROM answer WHERE idea IN ({marks}) AND {_EFFECTIVE} "
                "ORDER BY day DESC, id DESC",
                ids,
            ).fetchall()
            last = answered[0][2] if answered else ""

            def written(key: str) -> str:
                for each in (idea, *(view.ideas[i] for i in sources)):
                    if value := str(each.data.get(key, "")):
                        return value
                return ""

            return PracticeIdea(
                **self._row(view, idea.id, judged).model_dump(),
                why=PracticeWhy(
                    reason=found.reason,
                    times=found.times,
                    span_days=found.span_days,
                    ago_days=found.ago_days,
                ),
                builtin=idea.builtin,
                also=idea.also,
                words=written("words"),
                met_kind=written("met_kind"),  # pyright: ignore[reportArgumentType]
                met=written("met"),
                link=written("link"),
                question=idea.data.get("question", ""),
                first=[self._row(view, i, judged) for i in dict.fromkeys(first)],
                merged=[self._row(view, i, judged) for i in sources],
                uses=[PracticeUse(kind=k, text=t, day=d) for k, t, d, _ in events if k != "claim"],
                history=[PracticeAnswer(day=d, rating=r) for d, r, _ in answered[:20]],
                claimed=any(k == "claim" and at > last for k, _, _, at in events),
                cards=sum(view.resolve(c.idea) == idea.id for c in view.cards()),
                in_anki=sum(
                    view.resolve(c.idea) == idea.id and c.id in view.sent for c in view.cards()
                ),
            )

    def _event(self, db: sqlite3.Connection, idea: str, kind: str, text: str) -> None:
        db.execute(
            "INSERT INTO event (idea, kind, text, at, day) VALUES (?, ?, ?, ?, ?)",
            (idea, kind, text, self._stamp(), self._today().isoformat()),
        )

    def claim(self, identity: str) -> None:
        """ "I already know this." It counts only after the next right answer."""
        with self.store.open(write=True) as db:
            self._event(db, _View(db, self.deck).idea(identity).id, "claim", "")

    def use(self, identity: str, kind: str, text: str) -> None:
        if kind not in ("example", "used") or not text.strip():
            raise PracticeError("Write your example, or where you used it.")
        with self.store.open(write=True) as db:
            idea = _View(db, self.deck).idea(identity)
            self._event(db, idea.id, kind, text.strip()[:2000])

    def _write(self, db: sqlite3.Connection, idea: str, data: dict[str, Any], added: str) -> None:
        db.execute(
            "INSERT INTO idea VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (idea, json.dumps(data, ensure_ascii=False), added),
        )

    def _fields(self, view: _View, identity: str, fields: PracticeIdeaFields) -> dict[str, Any]:
        data = fields.model_dump(exclude_none=True)
        if "subject" in data and data["subject"] not in SUBJECTS:
            raise PracticeError("Choose a subject.")
        if "also" in data:
            data["also"] = [name.strip()[:80] for name in data["also"] if name.strip()]
        if "first" in data:
            data["first"] = [view.idea(i).id for i in data["first"] if view.resolve(i) != identity]
        return data

    def add(self, fields: PracticeIdeaFields) -> str:
        if not fields.name or not fields.subject:
            raise PracticeError("Give the idea a name and a subject.")
        identity = "u" + uuid.uuid4().hex[:16]
        with self.store.open(write=True) as db:
            data = self._fields(_View(db, self.deck), identity, fields)
            self._write(db, identity, data, self._today().isoformat())
        return identity

    def edit(self, identity: str, fields: PracticeIdeaFields) -> None:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            idea = view.idea(identity)
            data = self._fields(view, idea.id, fields)
            # Writing about a shipped idea puts it on the map.
            self._write(db, idea.id, {**idea.data, **data}, idea.added or self._today().isoformat())

    def remove(self, identity: str) -> None:
        """Take the person's own idea away. Its history is kept."""
        with self.store.open(write=True) as db:
            idea = _View(db, self.deck).idea(identity)
            if idea.builtin:
                raise PracticeError("Only your own ideas can be removed.")
            self._write(db, idea.id, {**idea.data, "removed": True}, idea.added)

    def merge(self, source: str, target: str) -> None:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            one, other = view.idea(source).id, view.idea(target).id
            if one == other:
                raise PracticeError("These are already one idea.")
            db.execute("INSERT INTO merge VALUES (?, ?, ?)", (one, other, self._stamp()))

    def unmerge(self, source: str) -> None:
        with self.store.open(write=True) as db:
            db.execute("DELETE FROM merge WHERE source=?", (source,))

    # Cards of the person's own

    def mine(self) -> PracticeMyCards:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            judged = self._judged(view)
            result: list[PracticeMine] = []
            for idea in reversed(list(view.ideas.values())):
                if idea.builtin or idea.id in view.removed:
                    continue
                card = view.own(idea)
                found = judged.get(view.resolve(idea.id))
                result.append(
                    PracticeMine(
                        id=idea.id,
                        card=card.id,
                        name=idea.name,
                        question=card.question,
                        answer=card.answer,
                        formula=card.formula,
                        link=idea.data.get("link", ""),
                        subject=idea.subject,
                        state=found.state if found else "met",
                        paused=bool(idea.data.get("paused")),
                        in_anki=card.id in view.sent,
                    )
                )
            return PracticeMyCards(
                cards=result, paper_line=self._setting(db, "paper_line", "on") == "on"
            )

    def add_card(self, fields: PracticeCardFields) -> str:
        return self.add(
            PracticeIdeaFields(
                name=_short(fields.question),
                subject=fields.subject,
                question=fields.question,
                words=fields.answer,
                link=fields.link,
            )
        )

    def study(self, chosen: PracticeStudy) -> PracticeStudied:
        """A selected piece becomes an idea, Met, with the person's first question."""
        formula = chosen.text.strip("$ \n") if _is_formula(chosen.text) else ""
        name = _short(formula or chosen.text)
        fields = PracticeIdeaFields(
            name=name,
            subject=chosen.subject,
            question=chosen.question,
            words=chosen.words,
            piece=chosen.text,
            formula=formula[:600],
            met_kind=chosen.met_kind,
            met=chosen.met,
            link=chosen.link,
        )
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            wanted = name.casefold()
            for idea in view.ideas.values():
                if idea.id in view.removed:
                    continue
                if wanted in (n.casefold() for n in (idea.name, *idea.also)):
                    found = view.idea(idea.id)
                    met = {"met_kind": chosen.met_kind, "met": chosen.met, "link": chosen.link}
                    data = {**{k: v for k, v in met.items() if v}, **found.data}
                    self._write(db, found.id, data, found.added or self._today().isoformat())
                    return PracticeStudied(id=found.id, name=found.name, existing=True)
            identity = "u" + uuid.uuid4().hex[:16]
            data = self._fields(view, identity, fields)
            self._write(db, identity, data, self._today().isoformat())
        return PracticeStudied(id=identity, name=name, existing=False)

    # Reading

    def _mentioned(self, view: _View, text: str) -> list[str]:
        """Ideas whose name, or another name, stands in the text exactly, as whole words."""
        found: dict[str, None] = {}
        for idea in view.ideas.values():
            if idea.id in view.removed:
                continue
            for name in (idea.name, *idea.also):
                if len(name) < 2 or (len(name) == 2 and name.isascii() and name.islower()):
                    continue
                # "SE" is a name, "se" is not.
                flags = 0 if len(name) <= 4 and name != name.lower() else re.IGNORECASE
                if re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text, flags):
                    found[view.resolve(idea.id)] = None
                    break
        return [i for i in found if i not in view.removed and i in view.ideas]

    def _shows_formula(self, view: _View, text: str) -> list[str]:
        wanted = _bare(text)
        if len(wanted) < 4:
            return []
        found: dict[str, None] = {}
        for card in view.cards():
            shown = _bare(card.formula)
            if len(shown) >= 4 and (wanted in shown or shown in wanted):
                found[view.resolve(card.idea)] = None
        return list(found)

    def explain(self, text: str) -> PracticeExplained:
        """What the cards that exist say about a selected piece. No model is asked."""
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            judged = self._judged(view)
            named = self._mentioned(view, text)
            if _is_formula(text):
                named = self._shows_formula(view, text) + named
            result: list[PracticeFound] = []
            for identity in list(dict.fromkeys(named))[:4]:
                idea = view.ideas[identity]
                mine = [c for c in view.cards() if view.resolve(c.idea) == identity]
                steady = [c for c in mine if c.kind in ("say", "word", "formula")]
                card = (steady or mine or [None])[0]
                if not card:
                    continue
                answer = idea.data.get("words", "") or card.answer
                if card.kind == "number" and not idea.data.get("words"):
                    answer = card.more
                if not answer:
                    continue
                state = judged[identity].state if identity in judged else "met"
                result.append(
                    PracticeFound(
                        idea=identity,
                        name=idea.name,
                        state=state,
                        answer=answer,
                        more="" if answer == card.more else card.more,
                        formula=card.formula,
                    )
                )
            return PracticeExplained(found=result)

    def mentions(self, text: str) -> PracticeMentions:
        """For the one quiet line in a paper. Only ideas that are on the person's map."""
        nothing = PracticeMentions(found=0, known=0, fading=0)
        if not self.store.exists():
            return nothing
        with self.store.open(write=True) as db:
            if self._setting(db, "paper_line", "on") != "on":
                return nothing
            view = _View(db, self.deck)
            judged = self._judged(view)
            found = [judged[i].state for i in self._mentioned(view, text) if i in judged]
            return PracticeMentions(
                found=len(found),
                known=sum(s in ("known", "used") for s in found),
                fading=found.count("fading"),
            )

    def paper_line(self, on: bool) -> None:
        with self.store.open(write=True) as db:
            self._set(db, "paper_line", "on" if on else "off")

    # Notes, never asked

    @property
    def _notes(self) -> notes.Notes:
        return notes.Notes(self.store.path.parent)

    def notes(self, search: str = "") -> PracticeNotes:
        return PracticeNotes(
            notes=[PracticeNote(**n.__dict__) for n in self._notes.all(search)],
            folder=str(self._notes.folder),
        )

    def add_note(self, fields: PracticeNoteFields) -> str:
        return self._notes.add(
            notes.Note(
                "",
                fields.text,
                title=fields.title,
                source=fields.source,
                link=fields.link,
                added=self._today().isoformat(),
            )
        )

    def edit_note(self, identity: str, text: str) -> None:
        self._notes.edit(identity, text)

    def remove_note(self, identity: str) -> None:
        self._notes.remove(identity)

    # Suggested by someone else

    def _questions(self, view: _View) -> list[str]:
        return [c.question for c in view.cards() if c.kind not in ("word", "number") and c.question]

    def suggest(self, suggestions: list[inbox.Suggestion], origin: str) -> int:
        """Only into the waiting list. Nothing here is asked until the person keeps it."""
        with self.store.open(write=True) as db:
            return inbox.add(db, suggestions, origin, self._stamp())

    def inbox(self) -> PracticeInbox:
        with self.store.open() as db:
            view = _View(db, self.deck)
            others = self._questions(view)
            result: list[PracticeSuggested] = []
            for identity, text, origin in db.execute(
                "SELECT id, data, origin FROM waiting ORDER BY id"
            ).fetchall():
                data = json.loads(text)
                result.append(
                    PracticeSuggested(
                        id=identity,
                        origin=origin,
                        similar=inbox.similar(data["question"], others),
                        **data,
                    )
                )
                others.append(data["question"])
            return PracticeInbox(cards=result)

    def keep(self, identity: int, fields: PracticeCardFields) -> str:
        """The person's yes, with the text as they left it."""
        name = _short(fields.question)
        card = "u" + uuid.uuid4().hex[:16]
        with self.store.open(write=True) as db:
            row = db.execute("SELECT origin FROM waiting WHERE id=?", (identity,)).fetchone()
            if not row:
                raise Moved("This card was already kept or discarded.")
            data = self._fields(
                _View(db, self.deck),
                card,
                PracticeIdeaFields(
                    name=name,
                    subject=fields.subject,
                    question=fields.question,
                    words=fields.answer,
                    link=fields.link,
                    met_kind="agent" if row[0] == "a coding agent" else "",
                    met=row[0],
                ),
            )
            self._write(db, card, data, self._today().isoformat())
            db.execute("DELETE FROM waiting WHERE id=?", (identity,))
        return card

    def discard(self, identity: int) -> None:
        with self.store.open(write=True) as db:
            db.execute("DELETE FROM waiting WHERE id=?", (identity,))

    # What a helper or a coding agent may be told

    def answered(self, card_id: str, turn: int) -> Shown:
        """This card and the person's answer, only once they have given it."""
        with self.store.open() as db:
            view = _View(db, self.deck)
            card = view.card(card_id)
            attempt = db.execute(
                "SELECT response, correct, gave_up FROM attempt WHERE card=? AND turn=?",
                (card.id, turn),
            ).fetchone()
            if not attempt:
                raise PracticeError("Answer first. A helper comes after your answer.")
            question = self._question(view, card)
            if question.turn != turn:
                # Rated already: the same question as it was then.
                if card.kind == "number":
                    problem = self._problem(card, turn)
                    question.question = card.question.format(**problem.values)
                question.options = [card.options[i] for i in self._order(card, turn)]
            reveal = self._reveal(view, card, turn, *attempt)
            response = reveal.response
            if card.kind in ("code", "mistake") and response.isdigit():
                shown = question.options if card.kind == "code" else list(card.lines)
                response = shown[int(response)]
            material: dict[str, Any] = {
                "question": question.question,
                "formula": card.formula,
                "code": card.code or "\n".join(card.lines),
                "answer of the card": reveal.answer,
                "note of the card": reveal.more,
                "answer of the person": response or "I do not know",
            }
            if card.kind == "mistake":
                material["answer of the card"] = card.lines[card.right] + " is the wrong line."
            return Shown({k: v for k, v in material.items() if v}, view.idea(card.idea).subject)

    def known_names(self, most: int) -> list[str]:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            return [
                view.ideas[i].name
                for i, judged in self._judged(view).items()
                if judged.state in ("known", "used") and view.ideas[i].builtin
            ][:most]

    def subject_names(self) -> list[str]:
        with self.store.open() as db:
            off = self._off(db)
        return [name for identity, name in SUBJECTS.items() if identity not in off]

    def agent_today(self) -> dict[str, Any]:
        """Counts only: no question, no answer."""
        counts: dict[str, int] = {}
        if self.store.exists():
            with self.store.open(write=True) as db:
                view = _View(db, self.deck)
                done = self._done_today(db)
                for identity in self._plan(view):
                    card = view.card(identity)
                    if identity not in done and not self._elsewhere(view, card):
                        subject = view.idea(card.idea).subject
                        counts[subject] = counts.get(subject, 0) + 1
        return {
            "day": self._today().isoformat(),
            "waiting": sum(counts.values()),
            "by_subject": counts,
        }

    def agent_weak(self, most: int = 15) -> dict[str, Any]:
        """Often forgotten, by subject and title. Titles of the person's own ideas stay here."""
        found: list[dict[str, Any]] = []
        if self.store.exists():
            with self.store.open(write=True) as db:
                view = _View(db, self.deck)
                forgot: dict[str, int] = {}
                for (idea,) in db.execute(
                    f"SELECT idea FROM answer WHERE rating='forgot' AND {_EFFECTIVE}"
                ):
                    target = view.resolve(idea)
                    forgot[target] = forgot.get(target, 0) + 1
                for identity, times in sorted(forgot.items(), key=lambda i: (-i[1], i[0])):
                    idea = view.ideas.get(identity)
                    if idea and idea.builtin and identity not in view.removed:
                        found.append(
                            {"subject": idea.subject, "title": idea.name, "forgotten": times}
                        )
        return {"often_forgotten": found[:most]}

    # Anki, for the phone: a card sent there is asked only there

    def send_to_anki(
        self, *, subjects: list[str], ideas: list[str], own: bool, cards_: list[str]
    ) -> int:
        """Choose what goes. Returns how many cards are newly asked in Anki."""
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            wanted = {view.idea(i).id for i in ideas}
            added = 0
            for card in view.cards():
                if self._elsewhere(view, card):
                    continue
                idea = view.idea(card.idea)
                if (
                    idea.subject in subjects
                    or idea.id in wanted
                    or card.id in cards_
                    or (own and card.id.startswith(_OWN))
                ):
                    added += db.execute(
                        "INSERT OR IGNORE INTO anki VALUES (?, ?)", (card.id, self._stamp())
                    ).rowcount
            return added

    def anki_cards(self) -> PracticeAnki:
        with self.store.open() as db:
            view = _View(db, self.deck)
            found = [c for c in view.cards() if c.id in view.sent]
            return PracticeAnki(
                cards=[
                    PracticeSubjectCard(
                        card=c.id,
                        name=view.idea(c.idea).name,
                        kind=c.kind,
                        question="" if c.kind == "word" else re.sub(r"\{\w+\}", "…", c.question),
                    )
                    for c in found
                ]
            )

    def anki_file(self) -> bytes:
        """Every card that is in Anki now, so that importing again updates them all."""
        with self.store.open() as db:
            view = _View(db, self.deck)
            made: list[anki.Note] = []
            for card in view.cards():
                if card.id in view.sent:
                    idea = view.idea(card.idea)
                    made += anki.notes(card, idea.name, idea.subject)
        if not made:
            raise PracticeError("Choose what to send first.")
        return anki.package(made)

    def take_back(self, card: str = "") -> None:
        """Ask it here again. It stays in Anki until the person removes it there."""
        with self.store.open(write=True) as db:
            if card:
                db.execute("DELETE FROM anki WHERE card=?", (card,))
            else:
                db.execute("DELETE FROM anki")
            db.execute("DELETE FROM plan WHERE day=?", (self._today().isoformat(),))

    def bring_back(self, source: anki.Anki) -> PracticeBroughtBack:
        """Only the reviews of cards that are in Anki now. The same one counts once."""
        with self.store.open() as db:
            sent = {c for (c,) in db.execute("SELECT card FROM anki")}
        if not sent:
            raise PracticeError("No card is in Anki.")
        reviews, there = source.reviews(sent)
        result = PracticeBroughtBack(answers=0, missing=len(sent - there))
        zone = self.clock().tzinfo
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            changed: set[str] = set()
            for review in reviews:
                if review.card not in view.sent:
                    continue
                try:
                    card = view.card(review.card)
                except PracticeError:
                    continue
                # One a day for each card: the first press, which shows what was remembered.
                day = review.at.astimezone(zone).date().isoformat()
                if db.execute(
                    "SELECT 1 FROM answer WHERE card=? AND day=? AND via='anki'", (card.id, day)
                ).fetchone():
                    continue
                db.execute(
                    "INSERT INTO answer"
                    " (card, idea, turn, at, day, response, correct, gave_up, rating, via)"
                    " VALUES (?, ?, ?, ?, ?, '', NULL, 0, ?, 'anki')",
                    (
                        card.id,
                        card.idea,
                        self._turn(db, card.id),
                        review.at.isoformat(timespec="microseconds"),
                        day,
                        review.rating,
                    ),
                )
                changed.add(card.id)
                result.answers += 1
            for identity in changed:
                self._replay(db, identity)
        return result

    # Out and in

    def export(self) -> str:
        with self.store.open(write=True) as db:
            return transfer.export(db, self._notes)

    def take_in(self, content: str) -> PracticeImported:
        found = transfer.read(content)
        with self.store.open(write=True) as db:
            result = transfer.take(db, found)
        transfer.take_notes(self._notes, found, result)
        return result

    # Subjects

    def subjects(self) -> PracticeSubjects:
        with self.store.open(write=True) as db:
            view = _View(db, self.deck)
            off = self._off(db)
            judged = self._judged(view)
            askable = view.cards()
            result: list[PracticeSubject] = []
            for identity, name in SUBJECTS.items():
                mine = [c for c in askable if view.idea(c.idea).subject == identity]
                found = [judged.get(i) for i in {view.resolve(c.idea) for c in mine}]
                states_ = [j.state if j else "met" for j in found]
                result.append(
                    PracticeSubject(
                        id=identity,
                        name=name,
                        on=identity not in off,
                        known=sum(s in ("known", "used") for s in states_),
                        shaky=sum(s in ("learning", "fading") for s in states_),
                        new=states_.count("met"),
                        cards=[
                            PracticeSubjectCard(
                                card=c.id,
                                name=view.idea(c.idea).name,
                                kind=c.kind,
                                # A word card can be asked either way round; do not give it away.
                                # A number card's numbers are only chosen when it is asked.
                                question=""
                                if c.kind == "word"
                                else re.sub(r"\{\w+\}", "…", c.question),
                            )
                            for c in mine
                        ],
                    )
                )
            return PracticeSubjects(subjects=result, badge=self._setting(db, "badge", "on") == "on")

    def switch(self, subject: str, on: bool) -> None:
        if subject not in SUBJECTS:
            raise PracticeError("Choose a subject.")
        with self.store.open(write=True) as db:
            off = self._off(db) - {subject} if on else self._off(db) | {subject}
            self._set(db, "subjects_off", json.dumps(sorted(off)))
            db.execute("DELETE FROM plan WHERE day=?", (self._today().isoformat(),))

    def badge(self, on: bool) -> None:
        with self.store.open(write=True) as db:
            self._set(db, "badge", "on" if on else "off")


__all__ = ["Moved", "Practice"]
