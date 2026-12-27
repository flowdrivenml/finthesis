"""The reader's own free API keys, in an owner-only file outside the repository.

They are never returned to the browser, logged, exported or written to notebooks.
"""

import json
import os
from pathlib import Path
from typing import cast

from forge.shared.errors import FinThesisError

NAMES = ("fred", "binance_key", "binance_secret")


def default_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "finthesis" / "news-keys.json"


class Keys:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path()

    def read(self) -> dict[str, str]:
        try:
            handle = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return {}
        with os.fdopen(handle) as file:
            try:
                value = json.load(file)
            except ValueError:
                return {}
        return cast("dict[str, str]", value) if isinstance(value, dict) else {}

    def write(self, values: dict[str, str]) -> None:
        """Set the named keys; an empty value removes one."""
        kept = self.read()
        for name, value in values.items():
            value = value.strip()
            if name not in NAMES or len(value) > 200 or any(not 33 <= ord(c) < 127 for c in value):
                # The value is not repeated in the message.
                raise FinThesisError("That does not look like an API key.")
            if value:
                kept[name] = value
            else:
                kept.pop(name, None)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        working = self.path.with_suffix(".new")
        working.unlink(missing_ok=True)
        handle = os.open(working, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(handle, "w") as file:
            json.dump(kept, file)
        working.replace(self.path)
