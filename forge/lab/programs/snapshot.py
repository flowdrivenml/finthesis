"""The code a run used: a fingerprint, a small copy, and the Git commit.

Data, builds, ``.env`` and anything that looks like a key are never copied.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from contextlib import suppress
from pathlib import Path

from .runs import CodeUsed

_FOLDERS = {
    ".git",
    ".runs",
    "target",
    "node_modules",
    "__pycache__",
    "data",
    "out",
    "venv",
    "build",
}
_DATA = re.compile(
    r"\.(parquet|csv|tsv|feather|arrow|jsonl|h5|hdf5|xlsx?|pkl|npy|npz|db|sqlite3?|zip|gz|zst|tar)$",
    re.I,
)
_SECRET_NAME = re.compile(
    r"^(\.env.*|.*\.(pem|key|p12|pfx)|id_(rsa|ed25519)|.*(secret|credential|password).*|data\.json)$",
    re.I,
)
# Text that looks like a key. Used for the copy of the code and for logs.
SECRET_TEXT = re.compile(
    r"""(?ix)(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)\b['"]?\s*[:=]\s*['"][^'"\s]{8,}['"]"""
    r"|\b(?:password|passwd|secret|token|api_?key)=[A-Za-z0-9_\-./+]{12,}"
    r"|https?://[^/\s:]+:[^/\s@]+@|-----BEGIN[\w\s]*PRIVATE\sKEY"
    r"|\b(?:ghp_|github_pat_|sk-|AKIA)[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9_\-.=]{16,}"
)
_ONE = 1024**2
_ALL = 20 * 1024**2
_MOST = 500


def _files(folder: Path) -> tuple[list[tuple[str, bytes]], list[str]]:
    kept: list[tuple[str, bytes]] = []
    left: list[str] = []
    total = 0
    for where, folders, names in os.walk(folder):
        folders[:] = sorted(
            f for f in folders if f not in _FOLDERS and not os.path.islink(os.path.join(where, f))
        )
        for name in sorted(names):
            path = Path(where, name)
            relative = path.relative_to(folder).as_posix()
            why = ""
            content = b""
            if path.is_symlink() or not path.is_file():
                why = "a link"
            elif _SECRET_NAME.match(name):
                why = "may hold keys or private paths"
            elif _DATA.search(name):
                why = "data"
            elif path.stat().st_size > _ONE or total > _ALL or len(kept) >= _MOST:
                why = "too large"
            else:
                content = path.read_bytes()
                if SECRET_TEXT.search(content.decode("utf-8", errors="ignore")):
                    why = "seems to hold a key"
            if why:
                if len(left) < 50:
                    left.append(f"{relative} ({why})")
                continue
            total += len(content)
            kept.append((relative, content))
    return kept, left


def _git(folder: Path, *words: str) -> str | None:
    git = shutil.which("git")
    if not git:
        return None
    # A repository's own settings must not start programs while it is looked at.
    safe = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    with suppress(OSError, subprocess.TimeoutExpired):
        done = subprocess.run(
            [git, "-C", str(folder), *safe, *words],
            capture_output=True,
            timeout=20,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
        if done.returncode == 0:
            return done.stdout.decode("utf-8", errors="replace")
    return None


def take(folder: Path, into: Path) -> CodeUsed:
    """Copy the source files to ``into/source`` and describe them."""
    kept, left = _files(folder)
    digest = hashlib.sha256()
    for relative, content in kept:
        digest.update(relative.encode() + b"\0" + hashlib.sha256(content).digest())
        target = into / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(0o444)
    code = CodeUsed(fingerprint="sha256:" + digest.hexdigest(), left_out=left)
    commit = _git(folder, "rev-parse", "--verify", "HEAD")
    if commit is None:
        return code
    code.commit = commit.strip()
    names = [relative for relative, _ in kept]
    status = _git(folder, "status", "--porcelain", "--untracked-files=all", "--", ".")
    code.changed = bool(status and status.strip())
    if code.changed and names:
        options = ["--no-ext-diff", "--no-textconv", "--relative"]
        diff = _git(folder, "diff", *options, "HEAD", "--", *names)
        if diff and len(diff) <= _ALL and not SECRET_TEXT.search(diff):
            (into / "changes.diff").write_text(diff, encoding="utf-8")
            (into / "changes.diff").chmod(0o444)
    return code
