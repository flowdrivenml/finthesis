"""Independent SQLite registries for each integration test."""

from collections.abc import AsyncIterator, Generator
from pathlib import Path

import pytest
import pytest_asyncio

from forge.shared.database.connection import database_environment
from forge.shared.database.sqlite import AsyncConnection, TupleRow
from forge.shared.database.testing import testing_connection, testing_dsn

ROOT = Path(__file__).resolve().parents[3]


@pytest_asyncio.fixture
async def database() -> AsyncIterator[AsyncConnection[TupleRow]]:
    async with testing_connection(testing_dsn(ROOT)) as connection:
        async with connection.transaction(force_rollback=True):
            yield connection


@pytest.fixture(autouse=True)
def testing_environment() -> Generator[None]:
    """Direct service calls use the testing registry in integration tests."""
    with database_environment(testing=True):
        yield


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from forge.shared.database import connection
    from forge.shared.database.migrations import migrate_database

    directory = tmp_path.parent / (tmp_path.name + "-registry")

    def isolated_directory(root: Path | None) -> Path:
        return directory

    monkeypatch.setattr(connection, "registry_directory", isolated_directory)
    migrate_database(testing=True)


@pytest.fixture
def engine_fingerprints(monkeypatch: pytest.MonkeyPatch) -> None:
    """Supply the verifier to disposable workspaces without a managed installation."""
    import hashlib
    import json
    import os
    from subprocess import CompletedProcess

    from forge.historical.engine import fingerprints
    from forge.shared.paths import ProjectPaths

    def executable(_: ProjectPaths) -> Path:
        return Path(
            os.environ.get(
                "FINTHESIS_TEST_NORMALIZE_BINARY", str(ROOT / ".bin/finthesis-normalize")
            )
        )

    monkeypatch.setattr(fingerprints, "resolve", executable)
    if os.environ.get("FINTHESIS_FORGE_INTEGRATION") == "1":
        return

    # Tests without a Rust installation still check each supplied digest against
    # fixture bytes. The opt-in suite uses the real Engine on the same fixtures.
    def check(argv: list[str], *, cwd: Path, timeout: None) -> CompletedProcess[str]:
        assert argv[1] == "--verify-sha256"
        payload = Path(argv[2]).read_bytes()
        request = json.loads(payload)
        assert request["schema_version"] == 1
        root = Path(request["root"])
        pins = request["pins"]
        assert "manifest.json" in pins and len(pins) >= 2
        for name, digest in pins.items():
            with (root / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    return CompletedProcess(argv, 1, "Fingerprint mismatch")
        return CompletedProcess(
            argv,
            0,
            json.dumps(
                {
                    "kind": "verified_fingerprints",
                    "schema_version": 1,
                    "artifacts_checked": len(pins),
                    "request_sha256": hashlib.sha256(payload).hexdigest(),
                }
            ),
        )

    monkeypatch.setattr(fingerprints, "supervised", check)
