"""The kinds of data Get data offers, and which source has each."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from forge.shared.switched_off import is_off

from .targets import ALL_NAMES


class KindSource(BaseModel):
    id: str
    name: str = ""
    # Since when, for each type of instrument the source has this for.
    spot: str | None = None
    perpetual: str | None = None
    future: str | None = None
    option: str | None = None
    # US stocks and ETFs.
    stock: str | None = None
    # What it asks of the person: Free, or Free key.
    price: str = "Free"
    # Levels, or what else sets this source's files apart.
    detail: str = ""
    note: str = ""
    # Whole months, published after the month ends.
    months: bool = False
    # Futures files appear about this many days late. Spot files do not.
    late: int = 0
    # For bars and prices: the sizes the source has files for.
    intervals: list[str] = []
    # It has its own page, with the source's own list of markets.
    page: bool = False
    # Only through finthesis-adapters: the page of the source that offers it.
    adapter: str = ""


class DataKind(BaseModel):
    id: str
    group: str
    name: str
    tag: str
    about: str
    # One day is offered as a try.
    try_day: bool = False
    # No source publishes it; people add their own files.
    own_files: bool = False
    sources: list[KindSource] = Field(default=[], validation_alias="source")


class DataTopicSource(BaseModel):
    name: str
    about: str
    call: str
    args: list[str]
    # Needs the user's own free key.
    key: bool = False
    # The column that says when the row could be known.
    published: str = ""


class DataTopic(BaseModel):
    id: str
    group: str
    name: str
    tag: str
    about: str
    ask: str
    note: str = ""
    sources: list[DataTopicSource] = Field(validation_alias="source")


class GetCatalogue(BaseModel):
    checked: str
    kinds: list[DataKind] = Field(validation_alias="market")
    topics: list[DataTopic] = Field(validation_alias="topic")


def load() -> GetCatalogue:
    """What can be got, without what is switched off."""
    found = _load()
    kinds = [
        kind.model_copy(update={"sources": [s for s in kind.sources if not is_off(s.id)]})
        for kind in found.kinds
    ]
    topics = [
        topic.model_copy(
            update={"sources": [s for s in topic.sources if not is_off(s.call.split(".")[0])]}
        )
        for topic in found.topics
    ]
    topics = [topic for topic in topics if topic.sources]
    return found.model_copy(update={"kinds": kinds, "topics": topics})


@lru_cache(maxsize=1)
def _load() -> GetCatalogue:
    text = Path(__file__).with_name("get_data.toml").read_text("utf-8")
    found = GetCatalogue.model_validate(tomllib.loads(text))
    for kind in found.kinds:
        for source in kind.sources:
            source.name = ALL_NAMES[source.id]
    return found
