"""Managed acquisition CLI fixtures and isolated testing-database cleanup."""

from collections.abc import Iterator
from pathlib import Path

import pytest

_VALID_DOCUMENT = """
version = 1

[interval]
start = 2026-09-01T00:00:00Z
end = 2026-09-03T00:00:00Z

[[requests]]
exchange = "bybit"
instrument_type = "spot"
market_category = "spot"
data_type = "trades"

[requests.scope]
kind = "instrument"
identifier = "BTCUSDT"
"""


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "forge").mkdir(parents=True)
    (root / "engine").mkdir()
    (root / "forge" / "pyproject.toml").write_text(
        '[project]\nname = "finthesis"\n',
        encoding="utf-8",
    )
    return root


@pytest.fixture
def request_file(workspace: Path) -> Path:
    source = workspace / "data/.config/workflows/data_engineering/acquisition/request.toml"
    source.parent.mkdir(parents=True)
    source.write_text(_VALID_DOCUMENT, encoding="utf-8")
    return source


# These fixtures are opt-in: configuration-only tests need no database.
@pytest.fixture
def isolated_acquisition(request_file: Path) -> Iterator[str]:
    import asyncio
    from uuid import uuid4

    from forge.shared.database.testing import testing_connection
    from forge.shared.database.testing import testing_dsn as registry_file

    dsn = registry_file()
    symbol = "FINTHESIS_TEST_" + uuid4().hex
    request_file.write_text(request_file.read_text().replace("BTCUSDT", symbol))

    async def cleanup() -> None:
        async with testing_connection(dsn) as connection, connection.transaction():
            prefix = str(request_file.parents[5] / "data/runs") + "/"
            # Only execution fixtures created under this test workspace.
            for table in ("execution_resources", "execution_attempts", "execution_runs"):
                runs = "(SELECT run_id FROM historical_execution_runs WHERE substr(artifact_root,1,length(?))=?)"
                clause = (
                    f"attempt_id IN (SELECT attempt_id FROM historical_execution_attempts WHERE run_id IN {runs})"
                    if table == "execution_resources"
                    else f"run_id IN {runs}"
                )
                await connection.execute(
                    f"DELETE FROM historical_{table} WHERE {clause}",
                    (prefix, prefix),
                )
            await connection.execute(
                """DELETE FROM historical_discovery_scans
                WHERE scope_json->>'scope_identifier' = ?""",
                (symbol,),
            )
            await connection.execute(
                """DELETE FROM historical_local_archives
                WHERE remote_archive_id IN (SELECT id FROM historical_remote_archives
                    WHERE scope_json->>'scope_identifier' = ?)""",
                (symbol,),
            )
            await connection.execute(
                """DELETE FROM historical_raw_objects
                WHERE scope_json->>'scope_identifier' = ?""",
                (symbol,),
            )

    try:
        yield symbol
    finally:
        asyncio.run(cleanup())
