"""Read desktop entries from the XDG data folders. Nothing is ever started."""

import os
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

LIMIT = 256 * 1024
FILES = 5000
# Apps outside the list are shown only for this work, never games or settings.
WANTED = frozenset(("Development", "Science"))
UNWANTED = frozenset(("Game", "Settings"))


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    icon: str
    command: tuple[str, ...]
    categories: frozenset[str]
    terminal: bool

    @property
    def for_work(self) -> bool:
        return bool(self.categories & WANTED) and not self.categories & UNWANTED


def data_folders() -> list[Path]:
    """In order of precedence: the user's own files win."""
    home = Path.home()
    own = Path(os.getenv("XDG_DATA_HOME") or home / ".local/share")
    system = os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    folders = [
        own,
        own / "flatpak/exports/share",
        *(Path(item) for item in system.split(os.pathsep) if os.path.isabs(item)),
        # Studio may have been started from a shell that did not add these.
        Path(os.getenv("FINTHESIS_FLATPAK_SYSTEM") or "/var/lib/flatpak/exports/share"),
        Path(os.getenv("FINTHESIS_SNAP_SHARE") or "/var/lib/snapd/desktop"),
    ]
    return list(dict.fromkeys(folders))


def _values(path: Path) -> dict[str, str]:
    try:
        if not path.is_file() or path.stat().st_size > LIMIT:
            return {}
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found: dict[str, str] = {}
    inside = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            # Only the untranslated value of a key is used.
            found.setdefault(key.strip(), value.strip())
    return found


def _list(value: str) -> set[str]:
    return {item for item in value.split(";") if item}


def _words(value: str) -> tuple[str, ...]:
    """An Exec line without its field codes. There is no shell to interpret it."""
    try:
        words = shlex.split(value.replace("\\\\", "\\"))
    except ValueError:
        return ()
    kept: list[str] = []
    for word in words:
        # Flatpak's file forwarding markers surround a field code.
        if word in {"@@", "@@u", "--file-forwarding"} or (len(word) == 2 and word[0] == "%"):
            continue
        kept.append(word.replace("%%", "%"))
    return tuple(kept)


def _entry(identity: str, values: dict[str, str]) -> Entry | None:
    """None when the desktop entry rules say not to show it."""
    if values.get("Type") != "Application" or not values.get("Name"):
        return None
    if "true" in (values.get("Hidden"), values.get("NoDisplay")):
        return None
    current = set(filter(None, os.getenv("XDG_CURRENT_DESKTOP", "").split(":")))
    if "OnlyShowIn" in values and not current & _list(values["OnlyShowIn"]):
        return None
    if current & _list(values.get("NotShowIn", "")):
        return None
    if (check := values.get("TryExec")) and not shutil.which(check):
        return None
    command = _words(values.get("Exec", ""))
    if not command:
        return None
    return Entry(
        id=identity,
        name=values["Name"][:80],
        icon=values.get("Icon", ""),
        command=command,
        categories=frozenset(_list(values.get("Categories", ""))),
        terminal=values.get("Terminal") == "true",
    )


def scan() -> dict[str, Entry]:
    seen: set[str] = set()
    found: dict[str, Entry] = {}
    for folder in data_folders():
        applications = folder / "applications"
        try:
            paths = sorted(applications.rglob("*.desktop"))[:FILES]
        except OSError:
            continue
        for path in paths:
            identity = "-".join(path.relative_to(applications).parts).removesuffix(".desktop")
            if identity in seen:
                continue
            # The first file with an ID decides, even when it hides the app.
            seen.add(identity)
            if entry := _entry(identity, _values(path)):
                found[identity] = entry
    return found
