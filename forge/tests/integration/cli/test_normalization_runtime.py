"""Runtime CLI contracts against a real, disposable managed Engine/workspace."""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from forge.cli.main import main
from forge.historical.engine.runtime_config import RuntimeConfiguration, typed_value
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[4]
RUNTIME = ROOT / "engine/src/shared/historical/config/fixtures/runtime.toml"


@pytest.fixture(autouse=True)
def readable_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    # The relocated canonical link is wider than an 80-column terminal.
    monkeypatch.setenv("COLUMNS", "100")


@pytest.fixture(scope="module")
def runtime_engine(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    path = Path(
        os.environ.get("FINTHESIS_RUNTIME_TEST_ENGINE", ROOT / "target/debug/finthesis-normalize")
    )
    if not path.is_file():
        pytest.skip(
            "Supply FINTHESIS_RUNTIME_TEST_ENGINE pointing at a built normalization Engine."
        )
    probe = subprocess.run([str(path), "--runtime-schema"], capture_output=True, check=False)
    if probe.returncode:
        pytest.skip("Normalization Engine lacks --runtime-schema.")
    target = tmp_path_factory.mktemp("runtime-engine") / "finthesis-normalize"
    if shutil.which("strip"):
        stripped = subprocess.run(
            ["strip", "-o", str(target), str(path)], capture_output=True, check=False
        )
        if not stripped.returncode:
            target.chmod(0o755)
    if not target.exists():
        shutil.copy2(path, target)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return target, digest


@pytest.fixture
def runtime(workspace: Path, runtime_engine: tuple[Path, str]) -> Path:
    binary, digest = runtime_engine
    root = workspace / ".bin"
    root.mkdir()
    target = root / binary.name
    try:
        os.link(binary, target)
    except OSError:
        shutil.copy2(binary, target)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "targets": {"normalize": {"sha256": digest}},
            }
        )
    )
    path = workspace / "data/.config/engine/normalize.toml"
    path.parent.mkdir(parents=True)
    text = RUNTIME.read_text().replace("workers = 1", "workers  =  1  # Keep spacing")
    text = text.replace('action = "fail"', "action = 'fail'  # Keep quotes", 1)
    path.write_text("# Runtime test fixture\n" + text)
    return path


def invoke(workspace: Path, *arguments: str, machine: bool = False) -> int:
    global_args = ["--project-root", str(workspace)]
    if machine:
        global_args.append("--json")
    return main([*global_args, "normalize", "config", *arguments])


def test_conflicting_replacement_is_never_applied(workspace: Path, runtime: Path) -> None:
    service = RuntimeConfiguration(ProjectPaths(workspace, workspace / "data"))
    original = service.snapshot()
    pending = service.change_field(original, "resources.workers", "12")
    external = runtime.with_name("other.toml")
    external.write_bytes(original.data + b"# Concurrent edit\n")
    external.replace(runtime)
    with pytest.raises(FinThesisError, match="changed"):
        service.apply(pending)
    assert runtime.read_bytes() == original.data + b"# Concurrent edit\n"


def test_apply_revalidates_filesystem_dependent_constraints(
    workspace: Path,
    runtime: Path,
) -> None:
    service = RuntimeConfiguration(ProjectPaths(workspace, workspace / "data"))
    original = service.snapshot()
    proposed = service.change_field(original, "resources.scratch_path", "future-scratch")
    (workspace / "future-scratch").touch()
    with pytest.raises(FinThesisError, match="existing path must be a directory"):
        service.apply(proposed)
    assert runtime.read_bytes() == original.data
    assert not list(runtime.parent.glob(".normalize.toml.*.tmp"))


@pytest.mark.parametrize(
    ("raw", "expected"), [("1024", 1024), ("1.5 KiB", 1536), ("48GiB", 48 << 30), ("1TiB", 1 << 40)]
)
def test_exact_byte_value(raw: str, expected: int) -> None:
    assert (
        typed_value(
            {"path": "resources.memory_budget_bytes", "kind": "bytes", "integer_bits": 64}, raw
        )
        == expected
    )
