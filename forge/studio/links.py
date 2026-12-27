"""`finthesis://` links. One only fills in the import box; it starts nothing.

The link is left in a private file that the Studio page reads once, so no web
page can reach Studio with it.
"""

import os
import shutil
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from forge.lab.projects import fetch
from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio.session import private_directory

ENTRY = "finthesis-links.desktop"
_SCHEME = "x-scheme-handler/finthesis"
_FRESH = 600


def incoming(value: str) -> str:
    """The https link inside `finthesis://import?url=...`, and nothing else."""
    try:
        parts = urlsplit(value)
        query = parse_qs(parts.query, strict_parsing=True)
    except ValueError as exc:
        raise FinThesisError("That finthesis link cannot be read.") from exc
    if (
        len(value) > 2000
        or parts.scheme != "finthesis"
        or parts.netloc != "import"
        or parts.path not in ("", "/")
        or set(query) != {"url"}
        or len(query["url"]) != 1
    ):
        raise FinThesisError("Only finthesis://import?url=... links are understood.")
    return fetch.parse_link(query["url"][0]).source


def leave(context: ApplicationContext, link: str) -> None:
    path = private_directory(context) / "import-link"
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        stream.write(link)


def take(context: ApplicationContext) -> str:
    path = private_directory(context) / "import-link"
    with suppress(OSError, FinThesisError):
        old = time.time() - path.stat().st_mtime > _FRESH
        link = path.read_text(encoding="utf-8")
        path.unlink()
        if not old:
            return fetch.parse_link(link).source
    return ""


def _quoted(value: str) -> str:
    for char in ("\\", '"', "`", "$"):
        value = value.replace(char, "\\" + char)
    return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '"'


def _applications() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(data) / "applications"


def register(command: str, *, testing: bool) -> Path:
    """Tell this Linux desktop that FinThesis opens finthesis:// links."""
    if not sys.platform.startswith("linux") or not shutil.which("xdg-mime"):
        raise FinThesisError("finthesis:// links can only be registered on a Linux desktop.")
    entry = _applications() / ENTRY
    entry.parent.mkdir(parents=True, exist_ok=True)
    environment = "--testing" if testing else "--production"
    # A terminal, so a Studio started by a click is visible and can be closed.
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=FinThesis links\nNoDisplay=true\n"
        f"Terminal=true\nExec={_quoted(command)} studio link %u {environment}\n"
        f"MimeType={_SCHEME};\n",
        encoding="utf-8",
    )
    subprocess.run(["xdg-mime", "default", ENTRY, _SCHEME], check=True, timeout=30)
    return entry


def remove() -> bool:
    entry = _applications() / ENTRY
    found = entry.is_file()
    entry.unlink(missing_ok=True)
    return found
