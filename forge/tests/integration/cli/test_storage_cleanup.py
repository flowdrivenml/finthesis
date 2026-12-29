"""Preview-first CLI dispatch, immutable review selection and explicit apply."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path


class Connection:
    @asynccontextmanager
    async def transaction(self, *, readonly: bool) -> AsyncGenerator[None]:
        assert readonly
        yield


def test_ft_console_alias_is_the_same_cli() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[4]
    with (root / "forge/pyproject.toml").open("rb") as source:
        scripts = tomllib.load(source)["project"]["scripts"]
    assert scripts["ft"] == scripts["finthesis"] == "forge.cli.main:main"
