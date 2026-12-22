from pathlib import Path

import pytest

from forge.shared.database.connection import database_dsn
from forge.shared.database.status import DatabaseInspectionError, inspect_database


def test_damaged_registry_is_named_and_left_alone(tmp_path: Path) -> None:
    (tmp_path / "forge").mkdir()
    (tmp_path / "engine").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    path = Path(database_dsn(tmp_path, testing=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a sqlite registry" * 100)
    before = path.read_bytes()

    with pytest.raises(DatabaseInspectionError, match="damaged or is not a SQLite"):
        inspect_database(project_root=tmp_path, testing=True)

    assert path.read_bytes() == before
