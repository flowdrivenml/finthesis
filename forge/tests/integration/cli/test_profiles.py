"""Exercise profile commands without mutating the installed catalogue."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from forge.cli.main import main
from forge.historical.profiles.service import catalogue
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]
BYBIT = "bybit.spot.spot.trades"
PROFILE_IDS = ("okx.spot.spot.trades", BYBIT, "bybit.perpetual.linear.depth")


@pytest.fixture
def workspace(tmp_path: Path) -> ProjectPaths:
    (tmp_path / "forge").mkdir()
    (tmp_path / "forge/pyproject.toml").touch()
    (tmp_path / "engine").mkdir()
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    original = catalogue(ProjectPaths.resolve(root=ROOT))
    for item in PROFILE_IDS:
        relative = Path(item.rsplit(".", 1)[1]) / f"{item}.toml"
        dest = catalogue(paths) / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((original / relative).read_bytes())
    return paths


def command(
    paths: ProjectPaths, *args: str, as_json: bool = False, group: str = "normalize"
) -> int:
    flags = ["--json"] if as_json else []
    return main(["--project-root", str(paths.root), *flags, group, "profiles", *args])


def forbidden(*_: Any, **__: Any) -> Any:
    pytest.fail("Profile command called an unrelated dependency.")


def test_reference_is_current() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/engine/generation/generate_profile_schema.py"),
            "--check",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
