"""Rules a person reads and accepts before a source is asked for anything.

The date and the version of the text are kept beside the downloads. A changed
text is a new version, so it is asked again. Every request checks first.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

from forge.shared.errors import FinThesisError

from .base import Context, Rules, Web, write_atomic


class Accepted(BaseModel):
    version: str
    date: str


def _file(downloads: Path, source: str) -> Path:
    return downloads / ".rules" / f"{source}.json"


def accepted(downloads: Path, rules: Rules) -> Accepted | None:
    """The yes to the text as it reads now, if there is one."""
    try:
        found = Accepted.model_validate_json(_file(downloads, rules.source).read_bytes())
    except (OSError, ValueError):
        return None
    return found if found.version == rules.version else None


def accept(downloads: Path, rules: Rules, version: str) -> Accepted:
    if version != rules.version:
        raise FinThesisError("The rules have changed. Read them again.")
    said = Accepted(version=version, date=datetime.now(UTC).date().isoformat())
    write_atomic(_file(downloads, rules.source), said.model_dump_json().encode())
    return said


def withdraw(downloads: Path, rules: Rules) -> None:
    _file(downloads, rules.source).unlink(missing_ok=True)


def require(ctx: Context, rules: Rules) -> None:
    if accepted(ctx.downloads, rules) is None:
        raise FinThesisError(f"Read and accept the rules first. {rules.title}")


class RuledWeb(Web):
    """Every request, also a later page and a try after waiting, needs the yes."""

    def __init__(self, ctx: Context, label: str, per_second: float, rules: Rules) -> None:
        super().__init__(ctx, label, per_second)
        self.rules = rules

    async def __aenter__(self) -> RuledWeb:
        await super().__aenter__()
        return self

    async def get(self, url: str, **more: object) -> httpx.Response:
        require(self.ctx, self.rules)
        return await super().get(url, **more)  # pyright: ignore[reportArgumentType]

    async def _wait(self, response: httpx.Response) -> None:
        await super()._wait(response)
        require(self.ctx, self.rules)
