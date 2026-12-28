"""The kinds of data Get data offers, and which source has each."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

from .targets import NAMES


class KindSource(BaseModel):
    id: str
    name: str = ""
    # Since when, for each type of instrument the source has this for.
    spot: str | None = None
    perpetual: str | None = None
    future: str | None = None
    option: str | None = None
    note: str = ""


class DataKind(BaseModel):
    id: str
    group: str
    name: str
    tag: str
    about: str
    sources: list[KindSource] = Field(validation_alias="source")


class GetCatalogue(BaseModel):
    checked: str
    kinds: list[DataKind] = Field(validation_alias="market")


@lru_cache(maxsize=1)
def load() -> GetCatalogue:
    text = Path(__file__).with_name("get_data.toml").read_text("utf-8")
    found = GetCatalogue.model_validate(tomllib.loads(text))
    for kind in found.kinds:
        for source in kind.sources:
            source.name = NAMES[source.id]
    return found
