"""The recommended list: its schema and the one data file that fills it.

Studio's interface reads the same JSON file, so a tool is listed once.
"""

from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type Goal = Literal[
    "code", "ai", "notebooks", "ml", "data", "speed", "fpga", "terminal", "writing", "trading"
]
type Kind = Literal["desktop", "terminal", "python", "container"]
type Label = Literal["open_source", "free", "account"]
# How Studio opens a tool. "console" runs it in a terminal, "shell" opens a
# terminal beside it for tools that need arguments, "none" has nothing to open.
type Opens = Literal[
    "editor",
    "terminal",
    "default_terminal",
    "console",
    "shell",
    "desktop",
    "service",
    "notebook",
    "container",
    "none",
]
type Family = Literal["debian", "fedora", "arch"]

FILE = Path(__file__).with_name("catalogue.json")
ICONS = Path(__file__).with_name("icons")
FLATHUB_ID = r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*){2,}$"
PACKAGE = r"^[a-z0-9][a-z0-9+._-]*(@latest)?$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UvTool(Strict):
    package: str = Field(pattern=PACKAGE)
    python: str = Field(default="", pattern=r"^(3\.\d+)?$")
    # Packages added beside the tool, as `uv tool install --with`.
    extra: tuple[str, ...] = ()


class Container(Strict):
    """An app built from one reviewed commit and run with our Compose file."""

    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    source: str = Field(pattern=r"^https://github\.com/")
    version: str = Field(pattern=r"^v\d+\.\d+\.\d+$")
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    compose: str = Field(pattern=r"^[a-z0-9-]+\.yml$")
    health: str = Field(pattern=r"^/[a-z/]+$")
    platforms: tuple[str, ...]
    # Shown before installing, one line each.
    notes: tuple[str, ...] = ()


class Install(Strict):
    flathub: str = Field(default="", pattern=rf"^$|{FLATHUB_ID}")
    flathub_verified: bool = False
    uv_tool: UvTool | None = None
    project: str = Field(default="", pattern=rf"^$|{PACKAGE}")
    distro: dict[Family, str] = Field(default_factory=dict[Family, str])
    container: Container | None = None


class PackageIcon(Strict):
    """A logo that a Python package of Studio's own installation ships."""

    distribution: str
    path: str


class Tool(Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    name: str = Field(min_length=1, max_length=40)
    sentence: str = Field(min_length=1, max_length=80)
    goal: Goal
    kind: Kind
    label: Label
    website: str = Field(pattern=r"^$|^https://")
    license: str = Field(min_length=1)
    open: Opens
    desktop_ids: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    package: str = ""
    install: Install = Install()
    icon: str = ""
    # Extra names to look for in the desktop's icon theme.
    icon_names: tuple[str, ...] = ()
    package_icon: PackageIcon | None = None
    # The shorter name used when pinned to the sidebar.
    pin_name: str = Field(default="", max_length=20)
    # False: found and opened when installed, never offered to someone without it.
    recommended: bool = True
    verified: date


class GoalName(Strict):
    id: Goal
    name: str


class Catalogue(Strict):
    goals: tuple[GoalName, ...]
    tools: tuple[Tool, ...]


@cache
def load() -> Catalogue:
    return Catalogue.model_validate_json(FILE.read_bytes())


def tool(identity: str) -> Tool | None:
    return next((item for item in load().tools if item.id == identity), None)
