"""Notes are plain Markdown files of the person's own, one for each. They are never asked.

Files rather than rows, so that a note can be read, edited and kept with any tool.
A file that cannot be understood is shown as it is and never written over.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from .errors import PracticeError

VERSION = 1
_ID = re.compile(r"[A-Za-z0-9._-]{1,100}")
_HEAD = ("version", "title", "source", "link", "added")


@dataclass(frozen=True)
class Note:
    id: str
    text: str
    title: str = ""
    source: str = ""  # paper, article, page or empty
    link: str = ""
    added: str = ""
    broken: bool = False  # not in our form: shown whole, and left alone


def _line(value: str) -> str:
    return " ".join(value.split())[:300]


def render(note: Note) -> str:
    head = {
        "version": str(VERSION),
        "title": _line(note.title),
        "source": _line(note.source),
        "link": _line(note.link),
        "added": _line(note.added),
    }
    lines = "".join(f"{key}: {head[key]}\n" for key in _HEAD)
    return f"---\n{lines}---\n\n{note.text.strip()}\n"


def parse(identity: str, content: str) -> Note:
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n(.*)\Z", content, re.DOTALL)
    head: dict[str, str] = {}
    if match:
        for line in match[1].splitlines():
            key, colon, value = line.partition(":")
            if colon:
                head[key.strip()] = value.strip()
    if not match or head.get("version") != str(VERSION):
        return Note(identity, content, broken=True)
    return Note(
        identity,
        match[2].strip(),
        head.get("title", ""),
        head.get("source", ""),
        head.get("link", ""),
        head.get("added", ""),
    )


class Notes:
    def __init__(self, folder: Path) -> None:
        self.folder = folder / "notes"

    def _path(self, identity: str) -> Path:
        if not _ID.fullmatch(identity) or identity.startswith("."):
            raise PracticeError("That note is not here any more.")
        return self.folder / f"{identity}.md"

    def get(self, identity: str) -> Note:
        try:
            content = self._path(identity).read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError as error:
            raise PracticeError("That note is not here any more.") from error
        except OSError as error:
            raise PracticeError("This note cannot be read. It was not changed.") from error
        return parse(identity, content)

    def all(self, search: str = "") -> list[Note]:
        """Newest first. Also the files the person put there themselves."""
        if not self.folder.is_dir():
            return []
        found: list[Note] = []
        for path in self.folder.glob("*.md"):
            if not _ID.fullmatch(path.stem) or path.name.startswith(".") or not path.is_file():
                continue
            try:
                note = self.get(path.stem)
            except PracticeError:
                note = Note(path.stem, "", broken=True)
            whole = f"{note.title}\n{note.text}\n{note.link}".casefold()
            if search.strip().casefold() in whole:
                found.append(note)
        return sorted(found, key=lambda n: (n.added, n.id), reverse=True)

    def _save(self, path: Path, content: str) -> None:
        """Written beside and moved over, so that a crash leaves the old file whole."""
        aside = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(aside, "x", encoding="utf-8") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            aside.chmod(0o600)
            os.replace(aside, path)
        except OSError as error:
            raise PracticeError(
                "The note was not saved. Check the free space on your disk and try again."
            ) from error
        finally:
            aside.unlink(missing_ok=True)

    def add(self, note: Note) -> str:
        identity = note.id or f"{note.added}-{uuid.uuid4().hex[:8]}"
        path = self._path(identity)
        if path.exists():
            raise PracticeError("A note with that name is already there.")
        self._save(path, render(replace(note, id=identity, broken=False)))
        return identity

    def edit(self, identity: str, text: str) -> None:
        note = self.get(identity)
        if note.broken:
            raise PracticeError(f"Edit this file yourself, it was not changed: {identity}.md")
        if not text.strip():
            raise PracticeError("A note cannot be empty. Remove it instead.")
        self._save(self._path(identity), render(replace(note, text=text)))

    def remove(self, identity: str) -> None:
        """Taken off the list, but the file stays beside the others as .removed."""
        path = self._path(identity)
        try:
            aside = path.with_suffix(".removed")
            if aside.exists():
                aside = path.with_name(f"{identity}.{uuid.uuid4().hex[:6]}.removed")
            os.replace(path, aside)
        except FileNotFoundError:
            return
        except OSError as error:
            raise PracticeError("The note was not removed.") from error
