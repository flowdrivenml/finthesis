"""One announcement. A headline and a link, never the article."""

from typing import Literal

from pydantic import BaseModel

type Kind = Literal[
    "Listing",
    "Delisting",
    "Maintenance",
    "Rule change",
    "Rate decision",
    "Speech",
    "Economic release",
    "Filing",
    "Other",
]


class Found(BaseModel):
    """What a source said, before Studio adds when it first saw it."""

    source_id: str
    # UTC, "2026-12-09T19:00:00Z", or "2026-12-09" when the source gives no time.
    published_at: str
    type: Kind
    title: str
    url: str
    markets: list[str] = []
    # The source's own label.
    source_type: str = ""


class Item(Found):
    source: str
    # Set once and never changed.
    first_seen_at: str
    # Published while Studio was not checking this source.
    backfilled: bool
    # The source's later wording; `title` keeps the first.
    new_title: str = ""
    changed_at: str = ""
