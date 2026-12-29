"""A notebook's answer, saved to a file that a program's answer can be compared with.

from forge.datastore import save_result
save_result(frame, "volume")   # results/volume.parquet in the notebook's project
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import reads
from .store import StoreError

FOLDER = "results"
_NAME = re.compile(r"[\w][\w .-]{0,79}")


def digest(fingerprints: Iterable[str]) -> str:
    """One fingerprint for the files of a dataset that were read."""
    joined = "\n".join(sorted(fingerprints)).encode()
    return "sha256:" + hashlib.sha256(joined).hexdigest()


def _write(frame: Any, path: Path) -> None:
    if hasattr(frame, "sink_parquet"):  # Polars, lazy
        frame.sink_parquet(path)
    elif hasattr(frame, "write_parquet"):  # Polars
        frame.write_parquet(path)
    elif hasattr(frame, "to_parquet"):  # pandas
        frame.to_parquet(path)
    elif hasattr(frame, "schema") and hasattr(frame, "to_batches"):  # Arrow
        importlib.import_module("pyarrow.parquet").write_table(frame, path)
    else:
        raise StoreError("save_result takes a table: Polars, pandas or Arrow.")


def described(file: Path) -> dict[str, Any] | None:
    """What was noted about a saved result, if the file is still the one saved."""
    note = file.with_name(file.name + ".from.json")
    try:
        if note.is_symlink() or note.stat().st_size > 1024**2:
            return None
        found = json.loads(note.read_bytes())
        with file.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        return found if found["sha256"] == actual else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_result(frame: Any, name: str) -> Path:
    """Write ``results/<name>.parquet`` beside the notebooks, with what was read."""
    at = reads.running()
    if at is None:
        raise StoreError(
            "save_result works in a notebook of a project. Elsewhere, write the file "
            "yourself, for example frame.write_parquet('results/name.parquet')."
        )
    project, notebook = at
    if not _NAME.fullmatch(name):
        raise StoreError("Give the result a short name of letters, digits, spaces, - or _.")
    folder = project / FOLDER
    if folder.is_symlink():
        raise StoreError("The results folder is a link.")
    folder.mkdir(exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# Saved results stay on this computer.\n*\n")
    file = folder / f"{name}.parquet"
    note = file.with_name(file.name + ".from.json")
    if file.is_symlink() or (file.exists() and not note.exists()):
        raise StoreError(f"results/{file.name} is there already and was not saved by this.")
    temporary = folder / f".{name}.{os.getpid()}.tmp.parquet"
    try:
        _write(frame, temporary)
        with temporary.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        read: dict[str, list[str]] = {}
        for item in reads.in_session(project, notebook):
            key = f"{item.kind}:{item.name}"
            read.setdefault(key, []).extend(f.fingerprint for f in item.files)
        said = {
            "finthesis": 1,
            "notebook": notebook,
            "saved": datetime.now(UTC).isoformat(timespec="seconds"),
            "sha256": actual,
            "data": {key: digest(set(files)) for key, files in sorted(read.items())},
        }
        os.replace(temporary, file)
        note.write_text(json.dumps(said, indent=1) + "\n")
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Saved to results/{file.name}. Compare it in the project's Code tab.")
    return file
