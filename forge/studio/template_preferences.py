"""Per-checkout favorites and recently used templates, kept outside the workspace."""

import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.session import private_directory

_FILE = "templates.json"
_LIMIT = 256 * 1024
_RECENT = 12

type Identifier = Annotated[str, Field(min_length=1, max_length=300)]


class TemplatePreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    favorites: list[Identifier] = Field(default_factory=list[str], max_length=500)
    recent: list[Identifier] = Field(default_factory=list[str], max_length=_RECENT)


class TemplateChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template: Identifier | None = None
    favorite: bool | None = None
    used: bool = False
    clear_recent: bool = False


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/template-preferences")

    def load() -> TemplatePreferences:
        try:
            path = private_directory(context) / _FILE
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return TemplatePreferences()
                return TemplatePreferences.model_validate_json(stream.read(_LIMIT))
        except FileNotFoundError:
            return TemplatePreferences()
        except (OSError, ValidationError):
            # Browsing preferences are disposable. Never block the library on them.
            return TemplatePreferences()

    @routes.get("")
    def read() -> TemplatePreferences:
        return load()

    @routes.post("")
    def update(body: TemplateChoice) -> TemplatePreferences:
        value = load()
        key = body.template
        if key and body.favorite is not None:
            value.favorites = [item for item in value.favorites if item != key]
            if body.favorite:
                value.favorites = [*value.favorites, key][-500:]
        if key and body.used:
            value.recent = [key, *(i for i in value.recent if i != key)][:_RECENT]
        if body.clear_recent:
            value.recent = []
        try:
            folder = private_directory(context)
            with TemporaryDirectory(dir=folder) as pending:
                path = Path(pending) / _FILE
                path.write_text(value.model_dump_json(), encoding="utf-8")
                path.chmod(0o600)
                path.replace(folder / _FILE)
        except OSError:
            raise FinThesisError("Cannot save template preferences.") from None
        return value

    return routes
