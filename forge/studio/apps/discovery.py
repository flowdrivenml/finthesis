"""What is installed: desktop files, commands and Python packages.

Finding an app only reads files. The result is kept until something changes it.
"""

import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from importlib.metadata import distributions
from pathlib import Path

from packaging.utils import canonicalize_name

from forge.studio.apps import catalogue, desktop_files

AGE = 300
LAUNCHERS = frozenset(("snap", "flatpak"))


@dataclass(frozen=True)
class Found:
    tool: catalogue.Tool
    program: str = ""
    entry: desktop_files.Entry | None = None
    version: str | None = None
    # In Studio's own Python, so Studio can open it for any project.
    built_in: bool = False

    @property
    def installed(self) -> bool:
        return bool(self.program or self.entry or self.built_in)


@dataclass(frozen=True)
class Scan:
    tools: dict[str, Found]
    # Developer and science apps that are not on the list.
    others: dict[str, desktop_files.Entry] = field(default_factory=dict[str, desktop_files.Entry])
    made: float = 0.0


def bin_folder() -> Path:
    """Where `uv tool install` puts programs, which PATH may not include yet."""
    chosen = os.getenv("UV_TOOL_BIN_DIR") or os.getenv("XDG_BIN_HOME")
    return Path(chosen) if chosen else Path.home() / ".local/bin"


def search_path() -> str:
    own = str(Path(sys.executable).parent) if sys.prefix != sys.base_prefix else ""
    parts = os.getenv("PATH", os.defpath).split(os.pathsep)
    kept = [item for item in parts if os.path.isabs(item) and item != own]
    return os.pathsep.join(dict.fromkeys([*kept, str(bin_folder())]))


def packages(site: list[str] | None = None) -> dict[str, str]:
    """Installed distributions and versions, read without running any Python."""
    listed = distributions() if site is None else distributions(path=site)
    found: dict[str, str] = {}
    for item in listed:
        if name := item.metadata["Name"]:
            found.setdefault(canonicalize_name(name), item.version)
    return found


def environment_packages(python: Path) -> dict[str, str]:
    """The packages of an environment, found from its interpreter's location."""
    if python == Path(sys.executable):
        return packages()
    library = python.parent.parent / "lib"
    return packages([str(item) for item in sorted(library.glob("python*/site-packages"))])


def _same(command: str, program: str, path: str) -> bool:
    found = shutil.which(command, path=path)
    if not found:
        return False
    real = os.path.realpath(found)
    # Every snap command links to `snap` itself, which says nothing about the app.
    if os.path.basename(real) in LAUNCHERS:
        return os.path.abspath(found) == os.path.abspath(program)
    return real == os.path.realpath(program)


def scan() -> Scan:
    entries = desktop_files.scan()
    path = search_path()
    own = packages()
    tools: dict[str, Found] = {}
    claimed: set[str] = set()
    for item in catalogue.load().tools:
        matches = [entries[key] for key in item.desktop_ids if key in entries]
        program = next(
            (found for name in item.commands if (found := shutil.which(name, path=path))), ""
        )
        # A distribution may name the desktop file its own way. It is the same
        # app when it starts the same program.
        if program:
            matches += [
                entry
                for entry in entries.values()
                if entry not in matches and _same(entry.command[0], program, path)
            ]
        claimed.update(entry.id for entry in matches)
        release = own.get(canonicalize_name(item.package)) if item.package else None
        tools[item.id] = Found(
            tool=item,
            program=os.path.abspath(program) if program else "",
            entry=matches[0] if matches else None,
            version=release,
            # Only tools Studio itself can open count, not its libraries.
            built_in=release is not None and item.open in ("service", "notebook"),
        )
    others = {
        "app." + key: entry
        for key, entry in entries.items()
        if key not in claimed and entry.for_work
    }
    return Scan(tools=tools, others=others, made=time.monotonic())


def in_environment(found: Found, python: Path) -> Found:
    """The tool as a project sees it, when its environment holds the program."""
    # Studio's own Python is not a place to run tools from.
    if found.program or python == Path(sys.executable):
        return found
    for name in found.tool.commands:
        program = python.parent / name
        if program.is_file() and os.access(program, os.X_OK):
            return replace(found, program=str(program))
    return found


class Cache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: Scan | None = None

    def get(self, *, refresh: bool = False) -> Scan:
        with self._lock:
            old = self._value
            if refresh or old is None or time.monotonic() - old.made > AGE:
                self._value = scan()
            assert self._value
            return self._value
