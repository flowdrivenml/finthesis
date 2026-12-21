"""Verification receipts must describe the exact selected files."""

import hashlib
import json
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest

from forge.historical.engine import fingerprints
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"schema_version": True},
        {"schema_version": 2},
        {"kind": "unverified"},
        {"request_sha256": "a" * 64},
        {"artifacts_checked": 1},
    ],
)
def test_selected_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, object]
) -> None:
    paths = ProjectPaths(tmp_path, tmp_path / "data")
    root = tmp_path / "publication"
    pins = {"manifest.json": "1" * 64, "parts/first.parquet": "2" * 64}

    def executable(_: ProjectPaths) -> Path:
        return tmp_path / "engine"

    def check(args: list[str], **kwargs: Any) -> CompletedProcess[str]:
        assert args[1] == "--verify-sha256"
        payload = Path(args[2]).read_bytes()
        assert json.loads(payload) == {"schema_version": 1, "root": str(root), "pins": pins}
        receipt = {
            "schema_version": 1,
            "kind": "verified_fingerprints",
            "artifacts_checked": 2,
            "request_sha256": hashlib.sha256(payload).hexdigest(),
            **change,
        }
        return CompletedProcess(args, 0, json.dumps(receipt))

    monkeypatch.setattr(fingerprints, "resolve", executable)
    monkeypatch.setattr(fingerprints, "supervised", check)
    # No publication files in this process. Only the Engine may open them.
    selection = {root / name: digest for name, digest in pins.items()}
    if not change:
        fingerprints.verify(paths, selection)
    else:
        with pytest.raises(FinThesisError, match="response differs"):
            fingerprints.verify(paths, selection)
