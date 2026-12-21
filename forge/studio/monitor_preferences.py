"""Private Studio defaults for opening the native Engine observer."""

import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, ValidationError

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.session import private_directory


class MonitorPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    monitor: bool = False
    terminal: Literal["default", "ghostty", "konsole"] = "default"
    hold: bool = False


def router(context: ApplicationContext) -> APIRouter:
    routes = APIRouter(prefix="/monitor-preferences")
    filename = "monitor.json"

    @routes.get("")
    def read() -> MonitorPreferences:
        try:
            path = private_directory(context) / filename
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_size > 512
                ):
                    raise FinThesisError("Invalid Studio monitor preferences file.")
                return MonitorPreferences.model_validate_json(stream.read(513))
        except FileNotFoundError:
            return MonitorPreferences()
        except (OSError, ValidationError):
            raise FinThesisError(
                "Cannot read Studio monitor preferences. Save them again in Configuration."
            ) from None

    @routes.post("")
    def save(body: MonitorPreferences) -> MonitorPreferences:
        try:
            folder = private_directory(context)
            with TemporaryDirectory(dir=folder) as pending:
                path = Path(pending) / filename
                path.write_text(body.model_dump_json(), encoding="utf-8")
                path.chmod(0o600)
                path.replace(folder / filename)
        except OSError:
            raise FinThesisError(
                "Cannot save Studio monitor preferences. Check access to Studio's state directory."
            ) from None
        return body

    return routes
