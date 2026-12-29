"""One key in OpenBB's own settings file, where OpenBB looks for it.

It is a readable file, not the system's password store. Only the one key is
changed; everything else in the file stays. Values are never returned.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, cast

from forge.shared.errors import FinThesisError


def settings_file() -> Path:
    return Path.home() / ".openbb_platform" / "user_settings.json"


def _read(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError):
        raise FinThesisError("OpenBB's settings file could not be read.") from None
    try:
        found: object = json.loads(text) if text.strip() else {}
    except ValueError:
        found = None
    if not isinstance(found, dict):
        # Writing over it would lose what the person has there.
        raise FinThesisError("OpenBB's settings file is not valid JSON. Nothing was changed.")
    found = cast("dict[str, Any]", found)
    if not isinstance(found.get("credentials", {}), dict):
        raise FinThesisError("OpenBB's settings file has no list of keys FinThesis understands.")
    return found


def has(name: str) -> bool:
    try:
        return bool(_read(settings_file()).get("credentials", {}).get(name))
    except FinThesisError:
        return False


def _write(path: Path, content: dict[str, Any]) -> None:
    # A link the person made stays a link.
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".settings-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(content, file, indent=4)
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save(name: str, value: str) -> None:
    path = settings_file()
    content = _read(path)
    content.setdefault("credentials", {})[name] = value
    _write(path, content)


def remove(name: str) -> None:
    path = settings_file()
    content = _read(path)
    if name in content.get("credentials", {}):
        del content["credentials"][name]
        _write(path, content)
