"""Anki, for the phone. A file goes out; on a click, the reviews of our cards come back.

The file is written here: an .apkg is a zip holding one SQLite file. Each note
keeps the same id in every export, so importing again updates it and never doubles.
Anki itself is only ever read, through the AnkiConnect add-on on this computer.
"""

from __future__ import annotations

import hashlib
import html
import json
import sqlite3
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

import httpx

from . import numbers
from .cards import Card
from .errors import PracticeError
from .states import Rating

NOTE_TYPE = "FinThesis"
PORT = 8765
ADD_ON = "https://ankiweb.net/shared/info/2055492159"
# A card with new numbers each time becomes this many fixed examples.
EXAMPLES = 3
_MODEL, _DECK = 1735689600001, 1735689600002
# Anki's four buttons: Again, Hard, Good, Easy.
RATINGS: dict[int, Rating] = {1: "forgot", 2: "hard", 3: "knew", 4: "knew"}
# Nothing else is ever asked of Anki: each of these only reads.
_READS = frozenset({"version", "findNotes", "notesInfo", "getReviewsOfCards"})


@dataclass(frozen=True)
class Note:
    id: str  # the card's id, with ~1, ~2… for fixed examples
    front: str
    back: str
    subject: str


@dataclass(frozen=True)
class Review:
    card: str
    at: datetime
    rating: Rating


def _text(value: str) -> str:
    return html.escape(value).replace("\n", "<br>")


def _code(value: str) -> str:
    return f"<pre><code>{html.escape(value.rstrip())}</code></pre>"


def notes(card: Card, name: str, subject: str) -> list[Note]:
    """The card as Anki can show it: text, MathJax formulas and code."""
    question = card.question or f"What is “{name}”?"
    formula = f"<div>\\[{html.escape(card.formula)}\\]</div>" if card.formula else ""
    front = f"<div>{_text(question)}</div>{formula}"
    back = f"<div>{_text(card.answer)}</div>"
    if card.kind == "number":
        made: list[Note] = []
        for each in range(1, EXAMPLES + 1):
            values = numbers.make(card.maker, f"{card.id}:anki{each}").values
            made.append(
                Note(
                    f"{card.id}~{each}",
                    f"<div>{_text(card.question.format(**values))}</div>{formula}",
                    f"<div>{_text(card.answer.format(**values))}</div>" + _more(card),
                    subject,
                )
            )
        return made
    if card.kind == "word":
        front = f"<div>What does this mean?</div><h3>{_text(card.question)}</h3>"
    elif card.kind == "code":
        if card.code:
            front += _code(card.code)
        # A fixed order, not always with the right one first.
        order = sorted(
            range(len(card.options)),
            key=lambda i: hashlib.sha256(f"{card.id}:{i}".encode()).digest(),
        )
        front += "<ol type=A>" + "".join(f"<li>{_code(card.options[i])}</li>" for i in order)
        front += "</ol>"
        back = f"<div>{'ABCDEFGH'[order.index(card.right)]}</div>" + _code(card.options[card.right])
    elif card.kind == "mistake":
        front += "<ol>" + "".join(f"<li>{_code(line)}</li>" for line in card.lines) + "</ol>"
        back = f"<div>Line {card.right + 1}</div>" + _code(card.lines[card.right])
    return [Note(card.id, front, back + _more(card), subject)]


def _more(card: Card) -> str:
    result = f"<p><i>{_text(card.more)}</i></p>" if card.more else ""
    if card.source.startswith(("https://", "http://")):
        link = html.escape(card.source, quote=True)
        result += f'<p><a href="{link}">{_text(card.source_name or "Source")}</a></p>'
    return result


def _number(text: str) -> int:
    """A steady id from a name, in the range Anki uses for its own."""
    return 10**12 + int(hashlib.sha256(text.encode()).hexdigest()[:12], 16)


_SCHEMA = """
CREATE TABLE col (id integer primary key, crt integer, mod integer, scm integer, ver integer,
  dty integer, usn integer, ls integer, conf text, models text, decks text, dconf text, tags text);
CREATE TABLE notes (id integer primary key, guid text, mid integer, mod integer, usn integer,
  tags text, flds text, sfld integer, csum integer, flags integer, data text);
CREATE TABLE cards (id integer primary key, nid integer, did integer, ord integer, mod integer,
  usn integer, type integer, queue integer, due integer, ivl integer, factor integer, reps integer,
  lapses integer, left integer, odue integer, odid integer, flags integer, data text);
CREATE TABLE revlog (id integer primary key, cid integer, usn integer, ease integer, ivl integer,
  lastIvl integer, factor integer, time integer, type integer);
CREATE TABLE graves (usn integer, oid integer, type integer);
"""


def _deck(identity: int, name: str, now: int) -> dict[str, Any]:
    return {
        "id": identity,
        "name": name,
        "mod": now,
        "usn": -1,
        "desc": "",
        "dyn": 0,
        "conf": 1,
        "collapsed": False,
        "browserCollapsed": False,
        "extendNew": 0,
        "extendRev": 0,
        **{key: [0, 0] for key in ("newToday", "revToday", "lrnToday", "timeToday")},
    }


def _model(now: int) -> dict[str, Any]:
    field: dict[str, Any] = {
        "sticky": False,
        "rtl": False,
        "font": "Arial",
        "size": 20,
        "media": [],
    }
    return {
        "id": _MODEL,
        "name": NOTE_TYPE,
        "type": 0,
        "mod": now,
        "usn": -1,
        "sortf": 1,
        "did": _DECK,
        "flds": [{"name": n, "ord": i, **field} for i, n in enumerate(("ID", "Front", "Back"))],
        "tmpls": [
            {
                "name": "Card",
                "ord": 0,
                "qfmt": "{{Front}}",
                "afmt": "{{FrontSide}}<hr id=answer>{{Back}}",
                "bqfmt": "",
                "bafmt": "",
                "did": None,
            }
        ],
        "css": ".card { font-family: sans-serif; font-size: 20px; text-align: left; }\n"
        "pre { white-space: pre-wrap; margin: 4px 0; }\n",
        "latexPre": "\\documentclass[12pt]{article}\n\\begin{document}\n",
        "latexPost": "\\end{document}",
        "latexsvg": False,
        "req": [[0, "any", [1]]],
        "tags": [],
        "vers": [],
    }


def package(made: list[Note], *, now: int | None = None) -> bytes:
    now = int(time.time()) if now is None else now
    dconf = {
        "1": {
            "id": 1,
            "name": "Default",
            "mod": 0,
            "usn": 0,
            "maxTaken": 60,
            "autoplay": True,
            "timer": 0,
            "replayq": True,
            "new": {"delays": [1, 10], "ints": [1, 4, 7], "initialFactor": 2500, "perDay": 20},
            "rev": {"perDay": 200, "ease4": 1.3, "ivlFct": 1, "maxIvl": 36500},
            "lapse": {"delays": [10], "mult": 0, "minInt": 1, "leechFails": 8, "leechAction": 0},
        }
    }
    with TemporaryDirectory() as folder:
        path = Path(folder) / "collection.anki2"
        db = sqlite3.connect(path)
        try:
            db.executescript(_SCHEMA)
            db.execute(
                "INSERT INTO col VALUES (1, ?, ?, ?, 11, 0, 0, 0, ?, ?, ?, ?, '{}')",
                (
                    now,
                    now * 1000,
                    now * 1000,
                    json.dumps({"curDeck": 1, "curModel": str(_MODEL), "nextPos": 1}),
                    json.dumps({str(_MODEL): _model(now)}),
                    json.dumps(
                        {
                            "1": _deck(1, "Default", now),
                            str(_DECK): _deck(_DECK, "FinThesis", now),
                        }
                    ),
                    json.dumps(dconf),
                ),
            )
            for place, note in enumerate(made):
                guid = "ft-" + hashlib.sha256(note.id.encode()).hexdigest()[:16]
                number = _number(note.id)
                checksum = int(hashlib.sha1(note.id.encode()).hexdigest()[:8], 16)
                db.execute(
                    "INSERT INTO notes VALUES (?, ?, ?, ?, -1, ?, ?, ?, ?, 0, '')",
                    (
                        number,
                        guid,
                        _MODEL,
                        now,
                        f" finthesis::{note.subject} ",
                        "\x1f".join((note.id, note.front, note.back)),
                        note.front,
                        checksum,
                    ),
                )
                db.execute(
                    "INSERT INTO cards VALUES (?, ?, ?, 0, ?, -1, 0, 0, ?, 0, 0, 0, 0, 0, 0, 0, 0, '')",
                    (number, number, _DECK, now, place + 1),
                )
            db.commit()
        finally:
            db.close()
        result = BytesIO()
        with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as file:
            file.write(path, "collection.anki2")
            file.writestr("media", "{}")
    return result.getvalue()


class Anki:
    """Reads our own cards' reviews from a running Anki. It changes nothing there."""

    def __init__(self, *, port: int = PORT, transport: httpx.BaseTransport | None = None) -> None:
        self.url = f"http://127.0.0.1:{port}"
        self._transport = transport

    def _ask(self, client: httpx.Client, action: str, **params: Any) -> Any:
        if action not in _READS:
            raise AssertionError(f"Practice only reads from Anki, not {action}")
        response = client.post(self.url, json={"action": action, "version": 6, "params": params})
        response.raise_for_status()
        found = response.json()
        if found.get("error"):
            raise PracticeError(f"AnkiConnect refused: {str(found['error'])[:200]}")
        return found["result"]

    def reviews(self, sent: set[str]) -> tuple[list[Review], set[str]]:
        """The reviews of the cards that were sent, and which of those Anki still has."""
        try:
            with httpx.Client(timeout=30, trust_env=False, transport=self._transport) as client:
                self._ask(client, "version")
                ids = self._ask(client, "findNotes", query=f'"note:{NOTE_TYPE}*"')
                found = cast(
                    "list[dict[str, Any]]",
                    self._ask(client, "notesInfo", notes=ids) if ids else [],
                )
                ours: dict[int, str] = {}
                for note in found:
                    identity = str(note.get("fields", {}).get("ID", {}).get("value", ""))
                    card = identity.split("~")[0]
                    if card in sent:
                        for each in note["cards"]:
                            ours[int(each)] = card
                history = cast(
                    "dict[str, list[dict[str, Any]]]",
                    self._ask(client, "getReviewsOfCards", cards=list(ours)) if ours else {},
                )
            result: list[Review] = []
            for number, reviews in history.items():
                if int(number) not in ours:
                    continue
                for review in reviews:
                    # Not a button press: a date set by hand, or nothing pressed.
                    if review.get("type") == 4 or review.get("ease") not in RATINGS:
                        continue
                    result.append(
                        Review(
                            ours[int(number)],
                            datetime.fromtimestamp(int(review["id"]) / 1000, UTC),
                            RATINGS[review["ease"]],
                        )
                    )
        except httpx.HTTPError as error:
            raise PracticeError(
                "Anki did not answer. Open Anki on this computer, with the AnkiConnect add-on."
            ) from error
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
            raise PracticeError("Anki sent something that cannot be read.") from error
        return sorted(result, key=lambda r: (r.at, r.card)), set(ours.values())
