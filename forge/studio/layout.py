"""The user's sidebar and pinned work, private and shared by Production and Testing.

This is display information. A missing or broken file means the default sidebar,
and nothing here creates, deletes or opens research.
"""

import os
import stat
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.session import shared_directory

_FILE = "layout.json"
_LIMIT = 256 * 1024
_PINS = 100
_writing = threading.Lock()

type ToolId = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")]
type PinKind = Literal["project", "notebook", "dataset", "recipe", "study"]
# Datasets, recipes and studies are only meaningful in the registry that pinned them.
_REGISTERED = frozenset(("dataset", "recipe", "study"))


class SidebarSection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: ToolId
    name: str = Field(min_length=1, max_length=40)
    tools: list[ToolId] = Field(default_factory=list[str], max_length=60)


class PinTarget(BaseModel):
    """A stable identity. The label is what was last seen, never used to find it."""

    model_config = ConfigDict(extra="forbid")
    kind: PinKind
    key: str = Field(min_length=1, max_length=300)
    project: str = Field(default="", max_length=40)
    label: str = Field(min_length=1, max_length=200)


class Pin(PinTarget):
    registry: str = Field(default="", max_length=80)


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(default=0, ge=0)
    # None keeps the built-in sidebar, so later default tools still appear.
    sections: list[SidebarSection] | None = Field(default=None, max_length=12)
    pins: list[Pin] = Field(default_factory=list[Pin], max_length=_PINS)
    noted: bool = False


class SectionsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    sections: list[SidebarSection] | None = Field(default=None, max_length=12)


class PinChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin: PinTarget
    action: Literal["pin", "unpin", "up", "down"]


def _same(a: PinTarget, b: PinTarget) -> bool:
    return (a.kind, a.key, a.project) == (b.kind, b.key, b.project)


def load(context: ApplicationContext) -> Layout:
    try:
        path = shared_directory(context) / _FILE
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return Layout()
            return Layout.model_validate_json(stream.read(_LIMIT))
    except (OSError, ValidationError):
        return Layout()


def _save(context: ApplicationContext, value: Layout) -> None:
    try:
        folder = shared_directory(context)
        with TemporaryDirectory(dir=folder) as pending:
            path = Path(pending) / _FILE
            path.write_text(value.model_dump_json(), encoding="utf-8")
            path.chmod(0o600)
            path.replace(folder / _FILE)
    except OSError:
        raise FinThesisError("Cannot save the sidebar.") from None


def follow(
    context: ApplicationContext, project: str, file: str, target: str, output: str | None
) -> None:
    """Keep a notebook pin on its file after a rename, move or delete."""
    with _writing:
        value = load(context)
        old = "notebooks/" + file.removeprefix("notebooks/")
        found = [p for p in value.pins if (p.kind, p.key, p.project) == ("notebook", old, project)]
        if not found:
            return
        for pin in found:
            if output:
                pin.key, pin.project, pin.label = "notebooks/" + output, target, output
            else:
                value.pins.remove(pin)
        _save(context, value)


def router(context: ApplicationContext, registry: str | None) -> APIRouter:
    routes = APIRouter(prefix="/layout")
    scope = ("testing" if context.testing else "production") + ":" + (registry or "")

    def visible(value: Layout) -> Layout:
        value.pins = [p for p in value.pins if p.registry in ("", scope)]
        return value

    @routes.get("")
    def read() -> Layout:
        return visible(load(context))

    @routes.post("/sections")
    def arrange(body: SectionsChange) -> Layout:
        with _writing:
            value = load(context)
            if body.revision != value.revision:
                raise FinThesisError("The sidebar changed in another window. Check it and retry.")
            value.sections = body.sections
            value.revision += 1
            _save(context, value)
        return visible(value)

    @routes.post("/pins")
    def pin(body: PinChange) -> Layout:
        target = body.pin
        tag = scope if target.kind in _REGISTERED else ""
        with _writing:
            value = load(context)
            mine = [p for p in value.pins if p.registry in ("", scope)]
            index = next(
                (i for i, p in enumerate(mine) if _same(p, target) and p.registry == tag), None
            )
            if body.action == "pin":
                if index is None:
                    if len(value.pins) >= _PINS:
                        raise FinThesisError("Unpin something first. The sidebar holds 100 pins.")
                    value.pins.append(Pin(**target.model_dump(), registry=tag))
            elif index is not None:
                at = value.pins.index(mine[index])
                if body.action == "unpin":
                    del value.pins[at]
                else:
                    # Swap with the neighbour this registry can see.
                    other = index + (-1 if body.action == "up" else 1)
                    if 0 <= other < len(mine):
                        to = value.pins.index(mine[other])
                        value.pins[at], value.pins[to] = value.pins[to], value.pins[at]
            _save(context, value)
        return visible(value)

    @routes.post("/noted")
    def noted() -> Layout:
        with _writing:
            value = load(context)
            value.noted = True
            _save(context, value)
        return visible(value)

    return routes
