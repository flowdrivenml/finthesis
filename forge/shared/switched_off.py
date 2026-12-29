"""Sources that are switched off: kept in the code, never shown, used or asked.

``switched_off.json`` beside this file is the one setting. The Studio pages read
the same file. To switch a source on again, take its entry out.
"""

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from urllib.parse import urlsplit

from forge.shared.errors import FinThesisError

# Each switched-off source and the hosts that must not be asked.
OFF: dict[str, list[str]] = {
    name: entry["hosts"]
    for name, entry in json.loads(Path(__file__).with_suffix(".json").read_bytes()).items()
}


def is_off(name: str) -> bool:
    return name.lower() in OFF


def check_url(url: str) -> None:
    """Refuse an address of a switched-off source, before anything is sent."""
    host = (urlsplit(url).hostname or "").rstrip(".")
    for name, hosts in OFF.items():
        if any(host == one or host.endswith("." + one) for one in hosts):
            raise FinThesisError(f"{name.title()} is switched off. Nothing was asked.")


class Offered[Value](Mapping[str, Value]):
    """A registry without the sources that are switched off."""

    def __init__(self, every: Mapping[str, Value]) -> None:
        self._every = dict(every)

    def __getitem__(self, name: str) -> Value:
        if is_off(name):
            raise KeyError(name)
        return self._every[name]

    def __iter__(self) -> Iterator[str]:
        return (name for name in self._every if not is_off(name))

    def __len__(self) -> int:
        return sum(1 for _ in self)
