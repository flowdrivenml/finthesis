"""A few dated facts about named projects, read in each project's own files.

A note is shown only for the exact repository it names. Nothing here judges a
project: it says what was seen, when, and where.
"""

from __future__ import annotations

import tomllib
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

BUILTIN = Path(__file__).with_name("notes.toml")


class ProjectNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["license", "later-candles"]
    label: str
    text: str
    url: str
    checked: date


class _Stored(ProjectNote):
    repository: str


@lru_cache(maxsize=1)
def _all() -> dict[str, list[ProjectNote]]:
    found: dict[str, list[ProjectNote]] = {}
    for entry in tomllib.loads(BUILTIN.read_text(encoding="utf-8"))["note"]:
        note = _Stored.model_validate(entry)
        found.setdefault(note.repository.casefold(), []).append(
            ProjectNote(**note.model_dump(exclude={"repository"}))
        )
    return found


def for_repository(full_name: str) -> list[ProjectNote]:
    return _all().get(full_name.casefold(), [])
