"""Delete everything from one source: its originals and anything made from them.

Notebooks and every other file stay. Only files inside FinThesis's data folder
go. A stop halfway leaves what can be deleted again by the same button.
"""

from __future__ import annotations

import contextlib
import shutil
from pathlib import Path

from pydantic import BaseModel

from forge.datastore.store import MANIFEST, Store


class Everything(BaseModel):
    datasets: list[str]
    files: int
    bytes: int


def _found(data: Store, source: str) -> list[tuple[str, str]]:
    """This source's datasets, and those made from them; made ones first."""
    mine: list[tuple[str, str]] = []
    others: list[tuple[str, str]] = []
    for entry in data.entries():
        (mine if entry.source == source else others).append((entry.kind, entry.name))
    names = {name for _, name in mine}
    for kind, name in others:
        if kind != "canonical":
            continue
        versions = data.load(name, kind).versions
        if any(item.get("name") in names for v in versions for item in v.made_from):
            mine.append((kind, name))
    return sorted(mine, key=lambda item: item[0] != "canonical")


def _folders(data: Store, downloads: Path, source: str) -> list[Path]:
    return [downloads / source, *(data.folder(kind, source) for kind in ("raw", "canonical"))]


def everything(data: Store, data_root: Path, folder: str, source: str) -> Everything:
    """What would go, and how much."""
    found = _found(data, source)
    root = data_root.resolve()
    files: set[Path] = set()
    for kind, name in found:
        dataset = data.load(name, kind)
        for version in dataset.versions:
            for file in version.files:
                files.add(data.location(dataset, file).resolve())
    for place in _folders(data, data_root / folder, source):
        if place.is_dir() and not place.is_symlink():
            files.update(
                p.resolve()
                for p in place.rglob("*.json*")
                if p.is_file() and p.name not in (MANIFEST, ".gitignore")
            )
    going = [p for p in files if p.is_relative_to(root) and p.is_file()]
    return Everything(
        datasets=sorted({name for _, name in found}),
        files=len(going),
        bytes=sum(p.stat().st_size for p in going),
    )


def delete(data: Store, data_root: Path, folder: str, source: str) -> Everything:
    said = everything(data, data_root, folder, source)
    for kind, name in _found(data, source):
        data.delete(name, kind, data_root)
    # What a stop halfway, or a half download, left behind.
    for place in _folders(data, data_root / folder, source):
        if place.is_dir() and not place.is_symlink() and not any(place.rglob(MANIFEST)):
            shutil.rmtree(place)
    for listing in (data_root / folder / ".lists").glob(f"{source}.*"):
        listing.unlink()
    for record in (data_root / folder / ".nothing").glob(f"{source}*"):
        with contextlib.suppress(FileNotFoundError):
            record.unlink()
    return said
