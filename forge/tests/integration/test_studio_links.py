"""A finthesis:// link only fills in the import box."""

import shutil
from pathlib import Path

import pytest

from forge.shared.errors import FinThesisError
from forge.startup.context import ApplicationContext
from forge.studio import links
from forge.tests.integration.test_studio_my_data import context  # noqa: F401  # pyright: ignore[reportUnusedImport]


def test_only_import_links_to_known_sites() -> None:
    assert links.incoming("finthesis://import?url=https%3A%2F%2Fgithub.com%2Fa%2Fb") == (
        "https://github.com/a/b"
    )
    for bad in (
        "finthesis://run?url=https://github.com/a/b",
        "finthesis://import?url=file:///etc/passwd",
        "finthesis://import?url=https://127.0.0.1/a/b",
        "finthesis://import?url=https://github.com/a/b&install=1",
        "finthesis://import?path=/tmp",
        "finthesis://import",
        "https://import?url=https://github.com/a/b",
    ):
        with pytest.raises(FinThesisError):
            links.incoming(bad)


def test_a_link_is_handed_over_once(
    context: ApplicationContext,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def private(_: ApplicationContext) -> Path:
        return tmp_path

    monkeypatch.setattr(links, "private_directory", private)
    assert links.take(context) == ""
    links.leave(context, "https://github.com/a/b")
    assert (tmp_path / "import-link").stat().st_mode & 0o77 == 0
    assert links.take(context) == "https://github.com/a/b"
    assert links.take(context) == ""


@pytest.mark.skipif(not shutil.which("xdg-mime"), reason="needs a Linux desktop tool")
def test_registering_writes_only_under_the_given_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    entry = links.register("/opt/my tools/ft", testing=True)
    assert entry.is_relative_to(tmp_path)
    assert 'Exec="/opt/my tools/ft" studio link %u --testing\n' in entry.read_text()
    assert links.remove() and not links.remove()
