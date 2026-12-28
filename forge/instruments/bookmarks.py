"""The instruments a person saved, by exchange, section and symbol. On this computer only."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from forge.instruments import store
from forge.instruments.values import array, obj

MOST = 5000

# "stocks", "etfs", "indices" and "forex" have no section, so theirs is empty.
type Key = tuple[str, str, str]


class Bookmarks:
    """One file, read again for each question and replaced whole."""

    def __init__(self, data_root: Path, *, testing: bool = False) -> None:
        self.path = store.folder(data_root) / ("saved-testing.json" if testing else "saved.json")
        self._lock = Lock()

    def every(self) -> dict[Key, str]:
        """Each saved instrument with the name it had, the newest first."""
        try:
            saved = obj(json.loads(self.path.read_bytes()))
        except (OSError, ValueError):
            return {}
        found: dict[Key, str] = {}
        for item in array(saved.get("instruments")):
            one = obj(item)
            exchange, section, symbol = (
                str(one.get(name) or "") for name in ("exchange", "section", "symbol")
            )
            if exchange and symbol:
                found[exchange, section, symbol] = str(one.get("name") or symbol)
        return found

    def change(self, key: Key, name: str | None) -> dict[Key, str]:
        """Save it under this name, or take it off the list with ``None``."""
        with self._lock:
            found = self.every()
            found.pop(key, None)
            if name is not None:
                if len(found) >= MOST:
                    raise ValueError(f"At most {MOST:,} instruments can be saved.")
                found = {key: name, **found}
            document = [
                {"exchange": exchange, "section": section, "symbol": symbol, "name": called}
                for (exchange, section, symbol), called in found.items()
            ]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                "w", dir=self.path.parent, suffix=".tmp", delete=False
            ) as pending:
                json.dump({"instruments": document}, pending, indent=1)
            os.replace(pending.name, self.path)
            return found
