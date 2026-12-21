"""Names pinned by the original on-disk format, independent of application branding.

Do not change the checksum of baseline migration 0001, its identity namespaces,
or the contents of a signed job. Never move a live SQLite database or its WAL.
"""

from pathlib import Path
from typing import Final

from forge.shared.errors import FinThesisError

SOURCE: Final = "marketforge_source"
SUBMISSION: Final = "marketforge_submission_sha256"
INSTRUMENT_NAMESPACE: Final = "marketforge:testing:historical:v1"
MERGE_IDENTITY: Final = "marketforge:historical:merge:v1"
BITGET: Final = "marketforge.exchange.bitget"
RETAINED_ENGINES: Final = {f"marketforge-{stage}" for stage in ("normalize", "merge", "convert")}


def existing_name(path: Path) -> Path:
    """Resolve a known managed filename in place. Never silently choose between two."""
    prior = path.with_name(path.name.replace("finthesis", "marketforge", 1))
    if prior == path or not (prior.exists() or prior.is_symlink()):
        return path
    if prior.is_symlink() or not prior.is_file():
        raise FinThesisError(f"Expected a regular legacy file for {path.name}.")
    if path.exists() or path.is_symlink():
        raise FinThesisError(
            f"Both current and legacy files exist for {path.name}. "
            "Stop all writers and resolve the duplicate before continuing."
        )
    return prior


def registry_filename(name: str, *, testing: bool) -> bool:
    return name == ("marketforge_test.sqlite3" if testing else "marketforge.sqlite3")
