"""Catalogue records shared by the discovery provider, store and queries."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Sort = Literal[
    "relevance",
    "fit",
    "stars",
    "forks",
    "updated",
    "created",
    "discovered",
    "release",
    "name",
    "trending7",
    "trending30",
    "growth",
]
Status = Literal["recent", "new", "active", "archived", "original", "fork"]
ResourceType = Literal[
    "library",
    "framework",
    "application",
    "dataset",
    "notebook",
    "educational",
    "research",
    "curated-list",
    "unknown",
]
Decision = Literal["hidden", "trading"]
Reason = Literal["not-trading", "not-useful"]
PackageState = Literal[
    "installed",
    "update",
    "managed",
    "available",
    "incompatible",
    "unknown",
    "repository",
    "unchecked",
]


class Repository(BaseModel):
    """One GitHub repository. ``id`` is the identity; the name may change."""

    id: int
    full_name: str
    owner: str
    owner_id: int
    name: str
    description: str | None = None
    language: str | None = None
    topics: list[str] = Field(default_factory=list[str])
    stars: int = 0
    forks: int = 0
    license: str | None = None
    archived: bool = False
    fork: bool = False
    created_at: str | None = None
    pushed_at: str | None = None
    homepage: str | None = None
    default_branch: str | None = None

    @property
    def url(self) -> str:
        return "https://github.com/" + self.full_name


class Filters(BaseModel):
    """A catalogue query. Values inside one field are OR; separate fields are AND."""

    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=200)
    # Views with their own membership: recent small projects, and learning material.
    emerging: bool = False
    learn: bool = False
    specializations: list[str] = Field(default_factory=list[str], max_length=32)
    categories: list[str] = Field(default_factory=list[str], max_length=64)
    category_mode: Literal["any", "all"] = "any"
    languages: list[str] = Field(default_factory=list[str], max_length=32)
    types: list[ResourceType] = Field(default_factory=list[ResourceType], max_length=16)
    ecosystems: list[str] = Field(default_factory=list[str], max_length=32)
    licenses: list[str] = Field(default_factory=list[str], max_length=32)
    status: list[Status] = Field(default_factory=list[Status], max_length=8)
    packages: list[PackageState] = Field(default_factory=list[PackageState], max_length=8)
    min_stars: int = Field(default=0, ge=0, le=10_000_000)
    updated_within: int = Field(default=0, ge=0, le=3650)
    sort: Sort | None = None
