"""Imported projects: a usual research project whose files are someone else's.

`research/<name>/` holds project.toml and `.import.json`, and the untouched files
in `source/`, so Git never sees anything FinThesis wrote. A folder used where it
is stays where it is and is only read.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import threading
import time
from collections.abc import Generator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from forge.lab import editors, projects
from forge.shared.errors import FinThesisError
from forge.shared.ownership import WorkspaceOwnership, acquire_file_lock
from forge.shared.paths import ProjectPaths

from . import fetch, needs, preview

RECORD = ".import.json"
_STAGING = ".importing-"
_UPLOADS = ".import-uploads"
_TEXT = 200_000
_NOTEBOOK = 8 * 1024**2
_LISTED = 5000
_DATA = {".csv", ".tsv", ".parquet", ".feather", ".arrow", ".h5", ".hdf5", ".xlsx", ".xls"} | {
    ".json",
    ".jsonl",
    ".pkl",
    ".npy",
    ".npz",
    ".db",
    ".sqlite",
    ".zip",
    ".gz",
}
_SCRIPTS = {".py", ".r", ".jl", ".sh", ".sql"}
_PACKAGES = re.compile(
    r"(uv\.lock|poetry\.lock|Pipfile(\.lock)?|pyproject\.toml|requirements[\w.-]*\.(txt|in)"
    r"|environment\.ya?ml|setup\.(py|cfg))"
)

type ImportKind = Literal["link", "zip", "file", "copy", "folder"]


class LargeFile(BaseModel):
    path: str
    size: int | None
    oid: str
    lfs: bool


class ImportRecord(BaseModel):
    kind: ImportKind
    # A link, or the path or file name the project came from.
    source: str
    folder: str = ""  # set only when the folder is used where it is
    ref: str = ""
    commit: str = ""
    focus: str = ""
    imported_at: float = 0
    large: list[LargeFile] = []
    notes: list[str] = []
    # The environment made for this import, and whether its code may run.
    environment: str = ""
    trusted: bool = False
    packages: str = ""  # what the environment was built for
    # Imported by the code but not installed, with the files that use it.
    left_out: dict[str, list[str]] = {}
    wanted: str = ""
    access: str = ""


class ImportEntry(BaseModel):
    path: str
    size: int
    kind: Literal["notebook", "script", "data", "packages", "document", "other"]


class ImportOverview(BaseModel):
    record: ImportRecord
    root: str
    files: list[ImportEntry]
    total: int
    readme: str
    readme_path: str
    license: str
    warnings: list[str]
    # The files ask for other packages than the environment was built for.
    packages_changed: bool = False


class ImportFile(BaseModel):
    path: str
    size: int
    notebook: preview.NotebookPreview | None = None
    text: str | None = None
    truncated: bool = False


class ImportSource(BaseModel):
    """Exactly one of link, path or upload."""

    link: str = ""
    path: str = ""
    upload: str = ""
    copy_folder: bool = True
    again: bool = False


def record(project: projects.Project) -> ImportRecord | None:
    file = project.directory / RECORD
    try:
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 4 * 1024**2:
            return None
        return ImportRecord.model_validate_json(file.read_bytes())
    except (OSError, ValueError):
        return None


def _save(directory: Path, item: ImportRecord) -> None:
    temporary = directory / f".{uuid4()}.tmp"
    temporary.write_text(item.model_dump_json(indent=2), encoding="utf-8")
    os.replace(temporary, directory / RECORD)


def update_record(project: projects.Project, **changes: object) -> None:
    item = record(project)
    if not item:
        raise FinThesisError("This project was not imported.")
    _save(project.directory, item.model_copy(update=changes))


def editable(project: projects.Project, notebook: str) -> Path | None:
    """The file behind "source/<path>", once the reader trusts the project."""
    if not notebook.startswith("source/"):
        return None
    item = record(project)
    if not item or not item.trusted:
        raise FinThesisError("Install the environment and say you trust this project first.")
    root = files_root(project).resolve()
    target = (root / notebook.removeprefix("source/")).resolve()
    if (
        not target.is_relative_to(root)
        or ".git" in target.relative_to(root).parts
        or target.suffix not in {".py", ".ipynb"}
        or not target.is_file()
    ):
        raise FinThesisError("That notebook is not in the project.")
    return target


def files_root(project: projects.Project) -> Path:
    item = record(project)
    if not item:
        raise FinThesisError("This project was not imported.")
    root = Path(item.folder) if item.folder else project.directory / "source"
    if root.is_symlink() or not root.is_dir():
        raise FinThesisError(f"The project's folder is gone: {root}")
    return root


def _origin(
    paths: ProjectPaths, request: ImportSource
) -> tuple[ImportKind, str, fetch.Link | None]:
    """What a request points at, and the value that says it was imported before."""
    given = [v for v in (request.link, request.path, request.upload) if v]
    if len(given) != 1:
        raise FinThesisError("Paste one link or path, or drop one thing.")
    if request.link:
        link = fetch.parse_link(request.link)
        return "link", link.source, link
    if request.upload:
        item = uploaded(paths, request.upload)
        if item.is_dir():
            return "copy", item.name, None
        return _by_suffix(item), item.name, None
    path = Path(request.path.strip()).expanduser()
    if not path.is_absolute():
        raise FinThesisError("Give the full path, starting with / or ~.")
    try:
        path = path.resolve(strict=True)
    except OSError as exc:
        raise FinThesisError("Nothing is at that path.") from exc
    workspace = paths.root.resolve()
    if path.is_dir():
        if path == Path.home().resolve() or len(path.parts) < 3 or workspace.is_relative_to(path):
            raise FinThesisError("Choose one project's folder, not a whole drive or home folder.")
        if path.is_relative_to(projects.root(paths).resolve()):
            raise FinThesisError("That folder already belongs to a FinThesis project.")
        return ("copy" if request.copy_folder else "folder"), str(path), None
    return _by_suffix(path), str(path), None


def _by_suffix(path: Path) -> ImportKind:
    if path.suffix.lower() == ".zip":
        return "zip"
    if path.suffix.lower() in {".ipynb", ".py"}:
        return "file"
    raise FinThesisError("Use a folder, a ZIP, or one .ipynb or .py file.")


def existing(paths: ProjectPaths, request: ImportSource) -> projects.Project | None:
    _, source, _ = _origin(paths, request)
    for project in projects.discover(paths).projects:
        item = record(project)
        if item and item.source.casefold() == source.casefold():
            return project
    return None


def _free_name(paths: ProjectPaths, wanted: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", wanted).strip("-_")[:80] or "imported"
    if base.casefold() == "templates" or re.fullmatch(r"[0-9a-fA-F-]{32,36}", base):
        base += "-project"
    taken = {p.name.casefold() for p in projects.discover(paths).projects}
    taken |= {p.name.casefold() for p in projects.root(paths).iterdir()}
    name, number = base, 2
    while name.casefold() in taken:
        name, number = f"{base}-{number}", number + 1
    return name


@contextmanager
def _staging(paths: ProjectPaths) -> Generator[Path]:
    """A hidden folder that is renamed into place only when everything is there."""
    base = projects.root(paths)
    base.mkdir(parents=True, exist_ok=True)
    directory = base / f"{_STAGING}{uuid4()}"
    directory.mkdir()
    with acquire_file_lock(directory / ".lock"):
        try:
            yield directory
        finally:
            if directory.exists():
                shutil.rmtree(directory, ignore_errors=True)


def clean(paths: ProjectPaths) -> None:
    """Remove what a crash or a closed Studio left behind."""
    base = projects.root(paths)
    if not base.is_dir():
        return
    for directory in base.glob(_STAGING + "*"):
        with suppress(FinThesisError, OSError), acquire_file_lock(directory / ".lock"):
            shutil.rmtree(directory)
    for upload in (base / _UPLOADS).glob("*"):
        with suppress(OSError):
            if time.time() - upload.stat().st_mtime > 86400:
                shutil.rmtree(upload)


def upload_path(paths: ProjectPaths, upload: str, relative: str) -> Path:
    """Where one dropped file is received. `relative` may include folders."""
    parts = relative.split("/")
    if (
        not re.fullmatch(r"[0-9a-f]{32}", upload)
        or not 1 <= len(parts) <= 32
        or any(p in {"", ".", ".."} or "\0" in p or "\\" in p or len(p) > 200 for p in parts)
    ):
        raise FinThesisError("That file name cannot be used.")
    return projects.root(paths).joinpath(_UPLOADS, upload, *parts)


def uploaded(paths: ProjectPaths, upload: str) -> Path:
    """The one dropped file, or the one dropped folder."""
    if not re.fullmatch(r"[0-9a-f]{32}", upload):
        raise FinThesisError("Drop the files again.")
    folder = projects.root(paths) / _UPLOADS / upload
    items = list(folder.iterdir()) if folder.is_dir() else []
    if len(items) != 1:
        raise FinThesisError("Drop one file or one folder.")
    return items[0]


def create(
    paths: ProjectPaths,
    request: ImportSource,
    progress: fetch.Progress,
    cancel: threading.Event,
    *,
    remote: str = "",
) -> projects.Project:
    kind, source, link = _origin(paths, request)
    if not request.again and existing(paths, request):
        raise FinThesisError("This was imported before. Open it, or import a second copy.")
    with _staging(paths) as staging:
        item = ImportRecord(kind=kind, source=source, imported_at=time.time())
        tree = staging / "source"
        origin = uploaded(paths, request.upload) if request.upload else Path(source)
        if link:
            done = fetch.clone(link, tree, progress, cancel, remote=remote)
            item.ref, item.commit, item.focus = done.ref, done.commit, done.focus
            item.large = [LargeFile(**asdict(f)) for f in done.large]
            item.notes = list(done.notes)
            item.wanted, item.access = done.wanted, done.access
            wanted = link.repo
        elif kind == "zip":
            fetch.unzip(origin, tree, progress, cancel)
            wanted = origin.stem
        elif kind == "file":
            tree.mkdir()
            shutil.copyfile(origin, tree / origin.name)
            item.focus, wanted = origin.name, origin.stem
        elif kind == "copy":
            item.notes = list(fetch.copy_folder(origin, tree, progress, cancel))
            wanted = origin.name
        else:
            item.folder, wanted = source, origin.name
        fetch.check(cancel)
        with _owned(paths, cancel):
            name = _free_name(paths, wanted)
            project = projects.Project(str(uuid4()), name, projects.root(paths) / name)
            (staging / "project.toml").write_text(
                projects.descriptor(project, description=_about(source, kind)), encoding="utf-8"
            )
            _save(staging, item)
            (staging / ".lock").unlink()
            os.rename(staging, project.directory)
    if request.upload:
        shutil.rmtree(projects.root(paths) / _UPLOADS / request.upload, ignore_errors=True)
    return project


def _about(source: str, kind: ImportKind) -> str:
    return ("Imported from " + source)[:500] if kind != "folder" else ("Folder " + source)[:500]


@contextmanager
def _owned(paths: ProjectPaths, cancel: threading.Event) -> Generator[None]:
    """Wait for another workspace change to finish before publishing."""
    deadline = time.monotonic() + 30
    while True:
        lease = WorkspaceOwnership(paths)
        try:
            lease.__enter__()
            break
        except FinThesisError:
            if time.monotonic() > deadline:
                raise
            fetch.check(cancel)
            time.sleep(0.2)
    try:
        yield
    finally:
        lease.__exit__(None, None, None)


def download(
    project: projects.Project,
    path: str,
    progress: fetch.Progress,
    cancel: threading.Event,
    *,
    remote: str = "",
) -> None:
    item = record(project)
    wanted = next((f for f in item.large if f.path == path), None) if item else None
    if not item or not wanted:
        raise FinThesisError("That file is not waiting to be downloaded.")
    url = remote or fetch.parse_link(item.source).url + ".git"
    with acquire_file_lock(project.directory / ".import.lock"):
        fetch.download_large(
            url,
            files_root(project),
            fetch.Large(**wanted.model_dump()),
            cancel,
            progress,
            item.access,
        )
        current = record(project) or item
        current.large = [f for f in current.large if f.path != path]
        _save(project.directory, current)


def history(
    project: projects.Project,
    progress: fetch.Progress,
    cancel: threading.Event,
) -> None:
    item = record(project)
    if not item or item.kind != "link":
        raise FinThesisError("Only projects imported from a link have older history to get.")
    with acquire_file_lock(project.directory / ".import.lock"):
        fetch.get_history(files_root(project), cancel, progress, item.access)


def _kind(root: Path, relative: str, size: int) -> str:
    path = Path(relative)
    suffix = path.suffix.lower()
    if _PACKAGES.fullmatch(path.name):
        return "packages"
    if suffix == ".ipynb":
        return "notebook"
    if suffix == ".py" and size <= _NOTEBOOK:
        with suppress(OSError, SyntaxError, ValueError, RecursionError):
            source = (root / relative).read_bytes()
            if b"marimo" in source and editors.marimo_source(source):
                return "notebook"
    if suffix in _SCRIPTS:
        return "script"
    if suffix in _DATA:
        return "data"
    if suffix in {".md", ".rst", ".txt", ".pdf"}:
        return "document"
    return "other"


def _license(root: Path, names: list[str]) -> str:
    for name in names:
        if "/" not in name and re.match(r"(?i)(licen[cs]e|copying|unlicense)\b", name):
            text = _read(root / name, 4000).decode("utf-8", "replace")
            for phrase, label in (
                ("MIT License", "MIT"),
                ("Permission is hereby granted, free of charge", "MIT"),
                ("Apache License", "Apache"),
                ("GNU AFFERO", "AGPL"),
                ("GNU LESSER", "LGPL"),
                ("GNU GENERAL PUBLIC", "GPL"),
                ("Mozilla Public", "MPL"),
                ("Redistribution and use in source and binary", "BSD"),
                ("This is free and unencumbered software", "Unlicense"),
            ):
                if phrase.lower() in text.lower():
                    return f"{label} (from {name})"
            return f"See {name}"
    return ""


def _read(path: Path, limit: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise FinThesisError("That is not a regular file.")
        return stream.read(limit)


def add_copy(project: projects.Project, path: str, text: str) -> str:
    """Write a new notebook beside the original, never over anything."""
    root = files_root(project).resolve()
    original = (root / path).resolve()
    if not original.is_relative_to(root) or ".git" in original.relative_to(root).parts:
        raise FinThesisError("That file is not in the project.")
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        copy = original.with_name(f"{original.stem}-with-my-data{suffix}{original.suffix}")
        try:
            with copy.open("x", encoding="utf-8") as stream:
                stream.write(text)
            break
        except FileExistsError:
            number += 1
    name = copy.relative_to(root).as_posix()
    # In a clone FinThesis made, the copy is not counted as a change to the project.
    item = record(project)
    exclude = root / ".git" / "info" / "exclude"
    if item and item.kind == "link" and exclude.is_file() and not exclude.is_symlink():
        with exclude.open("a", encoding="utf-8") as stream:
            stream.write("/" + re.sub(r"([*?\[\]\\!#])", r"\\\1", name) + "\n")
    return name


def asked(project: projects.Project) -> str:
    """A fingerprint of the packages the files ask for."""
    found = needs.detect(files_root(project))
    listed = sorted(f"{n.name.lower()}{n.specifier}" for n in found.needs)
    return hashlib.sha256(json.dumps([found.python, listed]).encode()).hexdigest()


def busy(stack: ExitStack, project: projects.Project) -> None:
    """Hold every editor lock, so nothing is open while files are replaced or removed."""
    held = [p.name for p in project.directory.glob(".editor-*.lock")]
    for lock in {".editor-lab.lock", *held}:
        key = lock.removeprefix(".editor-").removesuffix(".lock")
        stack.enter_context(editors.exclusive(project, key))


def check_updates(project: projects.Project, cancel: threading.Event) -> fetch.Updates:
    item = record(project)
    if not item or item.kind != "link" or not item.wanted:
        raise FinThesisError("Only projects imported from a link can be updated.")
    with acquire_file_lock(project.directory / ".import.lock"):
        return fetch.check_updates(
            files_root(project), item.wanted, item.commit, cancel, item.access
        )


def update(
    project: projects.Project, latest: str, progress: fetch.Progress, cancel: threading.Event
) -> None:
    item = record(project)
    if not item or item.kind != "link" or not item.wanted:
        raise FinThesisError("Only projects imported from a link can be updated.")
    with acquire_file_lock(project.directory / ".import.lock"), ExitStack() as stack:
        busy(stack, project)
        large, notes = fetch.update(
            files_root(project),
            item.wanted,
            item.commit,
            latest,
            cancel,
            progress,
            item.access,
        )
        # New code is asked about again before it runs.
        update_record(
            project,
            commit=latest,
            large=[LargeFile(**asdict(f)) for f in large],
            notes=list(notes),
            trusted=False,
        )


def overview(project: projects.Project) -> ImportOverview:
    root = files_root(project)
    item = record(project)
    assert item
    found: list[tuple[str, int]] = []
    env = False
    total = 0
    for base, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f != ".git" and f not in fetch.SKIPPED_FOLDERS)
        for name in sorted(names):
            path = Path(base, name)
            with suppress(OSError):
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                env |= name == ".env" or name.startswith(".env.")
                total += 1
                if len(found) < _LISTED:
                    found.append((path.relative_to(root).as_posix(), info.st_size))
        if total >= fetch.MAX_FILES:
            break
    names = [path for path, _ in found]
    readmes = sorted(
        (p for p in names if re.fullmatch(r"(?i)readme(\.\w+)?", p.rsplit("/", 1)[-1])),
        key=lambda p: (p.count("/"), not p.lower().endswith(".md"), p),
    )
    # A link to a folder reads that folder's README first.
    near = [p for p in readmes if item.focus and p.startswith(item.focus + "/")]
    readme = (near or [p for p in readmes if p.count("/") <= 1] or [""])[0]
    warnings = list(item.notes)
    if env:
        warnings.append("Contains a .env file, which may hold passwords. FinThesis never loads it.")
    return ImportOverview(
        record=item,
        root=str(root),
        files=[
            ImportEntry(path=path, size=size, kind=_kind(root, path, size))  # type: ignore[arg-type]
            for path, size in found
        ],
        total=total,
        readme=_read(root / readme, _TEXT).decode("utf-8", "replace") if readme else "",
        readme_path=readme,
        license=_license(root, names),
        warnings=warnings,
        packages_changed=bool(item.packages) and item.packages != asked(project),
    )


def view(project: projects.Project, path: str) -> ImportFile:
    """One file as text or as a notebook preview. Nothing is imported or run."""
    root = files_root(project).resolve()
    target = (root / path).resolve()
    name = target.name
    if (
        not target.is_relative_to(root)
        or ".git" in target.relative_to(root).parts
        or not target.is_file()
    ):
        raise FinThesisError("That file is not in the project.")
    if name == ".env" or name.startswith(".env."):
        raise FinThesisError("FinThesis does not open .env files.")
    size = target.stat().st_size
    result = ImportFile(path=path, size=size)
    suffix = target.suffix.lower()
    if suffix in {".ipynb", ".py"} and size <= _NOTEBOOK:
        source = _read(target, _NOTEBOOK)
        marimo = False
        if suffix == ".py":
            with suppress(SyntaxError, ValueError, RecursionError):
                marimo = editors.marimo_source(source)
        if suffix == ".ipynb" or marimo:
            result.notebook = preview.parse(source, "marimo" if marimo else "jupyter")
            return result
    data = _read(target, _TEXT + 1)
    if b"\0" not in data[:8192]:
        result.text = data[:_TEXT].decode("utf-8", "replace")
        result.truncated = len(data) > _TEXT
    return result


def notebooks(project: projects.Project) -> list[str]:
    """The notebooks among an imported project's own files."""
    if not record(project):
        return []
    found: list[str] = []
    with suppress(FinThesisError, OSError):
        root = files_root(project)
        for base, folders, names in os.walk(root):
            folders[:] = sorted(
                f for f in folders if f != ".git" and f not in fetch.SKIPPED_FOLDERS
            )
            for name in sorted(names):
                path = Path(base, name)
                if path.suffix.lower() not in {".py", ".ipynb"}:
                    continue
                with suppress(OSError):
                    info = path.lstat()
                    relative = path.relative_to(root).as_posix()
                    if (
                        stat.S_ISREG(info.st_mode)
                        and _kind(root, relative, info.st_size) == "notebook"
                    ):
                        found.append(relative)
            if len(found) >= 2000:
                break
    return found


def source_label(project: projects.Project) -> str:
    item = record(project)
    return item.source if item else ""
