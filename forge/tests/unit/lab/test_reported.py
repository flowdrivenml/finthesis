"""The reviewed list of repositories named in malware reports."""

from pathlib import Path

import pytest

from forge.lab.discovery import reported
from forge.lab.discovery.store import Store

SOURCE = "https://osv.dev/vulnerability/MAL-2026-1"


def listed(tmp_path: Path, repository: str, source: str = SOURCE) -> Path:
    path = tmp_path / "reported.toml"
    path.write_text(f'[[report]]\nrepository = "{repository}"\nsource = "{source}"\n')
    return path


def test_the_shipped_list_reads() -> None:
    assert reported.read(reported.BUILTIN) == {}


def test_an_entry_names_an_exact_address_and_a_published_report(tmp_path: Path) -> None:
    assert reported.read(listed(tmp_path, "Some-One/Repo")) == {"some-one/repo": SOURCE}
    for repository, source in (
        ("repo", SOURCE),
        ("a/b/c", SOURCE),
        ("owner/name*", SOURCE),
        ("a/b", "https://example.test/blog"),
    ):
        with pytest.raises(ValueError):
            reported.read(listed(tmp_path, repository, source))


def test_a_restored_repository_stays_restored(tmp_path: Path) -> None:
    store = Store(tmp_path / "data", tmp_path / "cache")
    store.hide_reported(7, "a/b", reported.note(SOURCE, "text"))
    assert store.decisions() == {7: "hidden"}
    [row] = store.hidden()
    assert SOURCE in str(row)
    store.undecide(7)
    store.hide_reported(7, "a/b", reported.note(SOURCE, "text"))
    assert store.decisions() == {}
