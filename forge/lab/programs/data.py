"""A program's data: ids become files only when it runs. The files are only read."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from forge.datastore.store import Dataset, Store, StoreError, is_deleted
from forge.getdata import use
from forge.lab import projects
from forge.shared.errors import FinThesisError

from .manifest import Language

_CSV = (".csv", ".csv.gz", ".tsv", ".tsv.gz")


class DataChoice(BaseModel):
    """A dataset, and the languages that can read it simply."""

    id: str
    name: str
    type: str
    kind: str
    # The short name it gets in a program.
    alias: str
    rust: bool
    sql: bool
    python: bool
    why: str = ""


class RunData(BaseModel):
    """What a run read, without any path."""

    alias: str
    id: str
    kind: str
    version: int
    fingerprint: str
    files: int
    bytes: int
    rows: int | None = None


@dataclass(frozen=True)
class Found:
    record: RunData
    files: list[Path]
    format: Literal["parquet", "csv"]


def _format(dataset: Dataset) -> Literal["parquet", "csv"] | None:
    names = [f.path.lower() for f in dataset.latest.files if not is_deleted(f)]
    if names and all(n.endswith(".parquet") for n in names):
        return "parquet"
    if names and all(n.endswith(_CSV) for n in names):
        return "csv"
    return None


def alias_of(type_: str) -> str:
    text = "".join(c if c.isascii() and c.isalnum() else "_" for c in type_.lower()).strip("_")
    return text if text and not text[0].isdigit() else f"data_{text}".strip("_")


def choices(store: Store) -> list[DataChoice]:
    found: list[DataChoice] = []
    canonical: set[str] = set()
    for kind, name in sorted(store.names(), key=lambda item: (item[1], item[0])):
        try:
            dataset = store.load(name, kind)
        except StoreError:
            continue
        if kind == "canonical":
            canonical.add(name)
        shape = _format(dataset)
        why = ""
        if shape is None:
            why = "These are the source's original files, not a table. Open them in a notebook."
        elif shape == "csv":
            why = "CSV files. SQL and Python read them; the Rust starter reads Parquet."
        found.append(
            DataChoice(
                id=f"raw:{name}" if kind == "raw" and name in canonical else name,
                name=name + (" (original files)" if kind == "raw" else ""),
                type=dataset.type,
                kind=kind,
                alias=alias_of(dataset.type),
                rust=shape == "parquet",
                sql=shape is not None,
                python=shape == "parquet",
                why=why,
            )
        )
    return found


def split(identity: str) -> tuple[str, str | None]:
    """A dataset's id as written in finthesis.toml: ``name`` or ``raw:name``."""
    kind, colon, name = identity.partition(":")
    if colon and kind in ("raw", "canonical"):
        return name, kind
    return identity, None


def find(store: Store, alias: str, identity: str, language: Language) -> Found:
    name, kind = split(identity)
    dataset = store.load(name, kind)
    version = dataset.latest
    state = store.state(dataset, version)
    if state != "ready" and not (state == "missing" and store.deleted(dataset, version)):
        raise FinThesisError(
            f"A file of {name} is {state}. Run `ft data check {name} --full` to look closer."
        )
    files = sorted(
        (f for f in version.files if not is_deleted(f)),
        key=lambda f: (f.start_time or 0, f.path),
    )
    shape = _format(dataset)
    if not files or shape is None or (language == "rust" and shape != "parquet"):
        raise FinThesisError(
            f"{name} cannot be read simply from this language: it is not "
            f"{'Parquet' if language == 'rust' else 'a table'}. Open it in a notebook."
        )
    digest = hashlib.sha256("\n".join(sorted(f.fingerprint for f in files)).encode())
    return Found(
        RunData(
            alias=alias,
            id=identity,
            kind=dataset.kind,
            version=version.version,
            fingerprint="sha256:" + digest.hexdigest(),
            files=len(files),
            bytes=sum(f.bytes for f in files),
            rows=None if any(f.rows is None for f in files) else sum(f.rows or 0 for f in files),
        ),
        [store.location(dataset, f).resolve() for f in files],
        shape,
    )


def note_use(store: Store, project: projects.Project, identity: str) -> None:
    """The project lists its datasets, as it does for notebooks, so they are not deleted."""
    name, kind = split(identity)
    use.record(store, project, name, store.load(name, kind).kind)
