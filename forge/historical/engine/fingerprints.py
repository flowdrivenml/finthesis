"""Explicit checks against a selected registry or conversion fingerprint inventory."""

import hashlib
import json
import re
from collections.abc import Mapping
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from forge.historical.engine.managed import resolve, supervised
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths


def verify(paths: ProjectPaths, pins: Mapping[Path, object]) -> None:
    """Ask the managed Engine to verify only the selected artifacts and shared manifest."""
    roots = [path.parent for path in pins if path.name == "manifest.json"]
    if len(roots) != 1 or not roots[0].is_absolute():
        raise FinThesisError("Expected one absolute shared manifest path.")
    root = roots[0]
    executable = resolve(paths)
    with TemporaryDirectory(prefix="finthesis-verify-") as directory:
        request = Path(directory) / "selection.json"
        for subset in batched(pins.items(), 4096):
            selected: dict[str, str] = {}
            for path, digest in subset:
                if not path.is_relative_to(root) or ".." in path.parts:
                    raise FinThesisError("Selected artifact escapes the publication.")
                if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                    raise FinThesisError("Selected artifact has no valid registered fingerprint.")
                selected[str(path.relative_to(root))] = digest
            payload = json.dumps(
                {"schema_version": 1, "root": str(root), "pins": selected}, ensure_ascii=False
            ).encode()
            request.write_bytes(payload)
            result = supervised(
                [str(executable), "--verify-sha256", str(request)], cwd=paths.root, timeout=None
            )
            if result.returncode:
                raise FinThesisError(
                    "Engine verification failed for the selected artifacts. "
                    + result.stdout[-2000:]
                )
            try:
                receipt = json.loads(result.stdout)
            except ValueError as exc:
                raise FinThesisError("Engine returned an invalid verification response.") from exc
            if not isinstance(receipt, dict):
                raise FinThesisError("Expected an Engine verification object.")
            response = cast(dict[str, object], receipt)
            if (
                type(response.get("schema_version")) is not int
                or type(response.get("artifacts_checked")) is not int
                or response
                != {
                    "schema_version": 1,
                    "kind": "verified_fingerprints",
                    "artifacts_checked": len(selected),
                    "request_sha256": hashlib.sha256(payload).hexdigest(),
                }
            ):
                raise FinThesisError("Engine verification response differs from the selection.")
