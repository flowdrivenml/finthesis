"""The person's own key for a source, in the system's password store.

Where there is none, the key is forgotten when Studio closes. It is never written
to a file, a project or a dataset.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import Any, cast

from forge.lab.discovery.login import Vault, secure
from forge.shared.errors import FinThesisError


class _Keyring:
    def __init__(self, backend: Any, source: str) -> None:
        self._backend, self._service = backend, f"finthesis-{source}"

    def load(self) -> str | None:
        return cast("str | None", self._backend.get_password(self._service, "account"))

    def save(self, value: str) -> None:
        self._backend.set_password(self._service, "account", value)

    def delete(self) -> None:
        self._backend.delete_password(self._service, "account")


def system_vault(source: str) -> Vault | None:
    try:
        keyring: Any = import_module("keyring")
        found = secure(keyring.get_keyring())
    except Exception:  # A broken desktop service must not break the page.
        return None
    return _Keyring(found, source) if found else None


class Keys:
    def __init__(self, vault: Callable[[str], Vault | None] = system_vault) -> None:
        self._vault = vault
        self._memory: dict[str, str] = {}

    def get(self, source: str) -> str | None:
        if source in self._memory:
            return self._memory[source]
        if (vault := self._vault(source)) is None:
            return None
        try:
            return vault.load()
        except Exception:
            return None

    def kept(self, source: str) -> bool:
        return source not in self._memory and self._vault(source) is not None

    def save(self, source: str, value: str) -> None:
        self._memory.pop(source, None)
        vault = self._vault(source)
        if vault is None:
            self._memory[source] = value
            return
        try:
            vault.save(value)
        except Exception:
            self._memory[source] = value

    def remove(self, source: str) -> None:
        self._memory.pop(source, None)
        if (vault := self._vault(source)) is not None:
            try:
                if vault.load() is not None:
                    vault.delete()
            except Exception:
                raise FinThesisError(
                    "The system's password store did not remove the key. Unlock it and try again."
                ) from None
