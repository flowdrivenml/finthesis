"""Deletion never follows symlinks, shared inodes, replaced files or unsafe paths."""

from pathlib import Path

import pytest

from forge.storage.managed_files import FileChanged, snapshot, unlink_reviewed


def test_remove_only_reviewed_inode(tmp_path: Path) -> None:
    root = tmp_path / "raw"
    folder = root / "attempt"
    folder.mkdir(parents=True)
    target = folder / "data.part"
    target.write_bytes(b"partial")
    expected = snapshot(root, "attempt/data.part")
    assert expected.size == 7
    target.unlink()
    target.write_bytes(b"replacement")
    with pytest.raises(FileChanged):
        unlink_reviewed(root, "attempt/data.part", expected)
    assert target.read_bytes() == b"replacement"
    fresh = snapshot(root, "attempt/data.part")
    unlink_reviewed(root, "attempt/data.part", fresh)
    assert not target.exists()


@pytest.mark.parametrize(
    "variant", ["leaf_symlink", "parent_symlink", "root_symlink", "hardlink", "traversal"]
)
def test_external_files_cannot_be_removed(tmp_path: Path, variant: str) -> None:
    root = tmp_path / "raw"
    root.mkdir()
    outside = tmp_path / "original"
    outside.write_bytes(b"original bytes")
    relative = "data.part"
    if variant == "leaf_symlink":
        (root / relative).symlink_to(outside)
    elif variant == "parent_symlink":
        (root / "parent").symlink_to(tmp_path, target_is_directory=True)
        relative = "parent/original"
    elif variant == "root_symlink":
        root.rmdir()
        root.symlink_to(tmp_path, target_is_directory=True)
        relative = "original"
    elif variant == "hardlink":
        (root / relative).hardlink_to(outside)
    else:
        relative = "../original"
    with pytest.raises(FileChanged):
        snapshot(root, relative)
    assert outside.read_bytes() == b"original bytes"


