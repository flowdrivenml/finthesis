"""Hide repositories that a published malware report names by their exact address.

Each is hidden once, as a removal the reader can see, check against its source and
restore. A restored repository stays restored.
"""

import re
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

BUILTIN = Path(__file__).with_name("reported.toml")
_NAME = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}")
_SOURCES = (
    "https://osv.dev/",
    "https://github.com/ossf/malicious-packages/",
    "https://github.com/advisories/",
)


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository: str
    source: str = Field(max_length=500)

    @field_validator("repository")
    @classmethod
    def _exact(cls, value: str) -> str:
        if not _NAME.fullmatch(value):
            raise ValueError("Write the repository as owner/name.")
        return value.casefold()

    @field_validator("source")
    @classmethod
    def _published(cls, value: str) -> str:
        if not value.startswith(_SOURCES):
            raise ValueError("Link the OSV or OpenSSF report.")
        return value


def read(path: Path) -> dict[str, str]:
    """``owner/name`` in lower case to the report that names it."""
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("report", [])
    return {item.repository: item.source for item in map(Report.model_validate, entries)}


@lru_cache(maxsize=1)
def reports() -> dict[str, str]:
    return read(BUILTIN)


def note(source: str, description: str | None) -> str:
    return f"Named in a published malware report: {source}" + (
        f"\n{description}" if description else ""
    )
