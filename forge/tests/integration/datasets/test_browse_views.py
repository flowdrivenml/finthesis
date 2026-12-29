"""Exercise the new projections against rollback-only registry evidence."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from forge.datasets import converted as converted_index
from forge.shared.database.sqlite import AsyncConnection

pytestmark = [pytest.mark.integration, pytest.mark.database]
START = 1793059200123456789
END = START + 8_000_000_000


@pytest.mark.asyncio
async def test_conversion_capability_distinguishes_missing_index_from_empty() -> None:
    connection = AsyncMock(spec=AsyncConnection)
    cursor = connection.execute.return_value
    cursor.fetchone.return_value = (None,)
    assert await converted_index.indexed_outputs(connection) == ([], "unavailable", [])
    assert connection.execute.await_count == 1

    index_cursor = AsyncMock()
    index_cursor.fetchone.return_value = ("historical_resolved_work",)
    identity_cursor = AsyncMock()
    identity_cursor.fetchone.return_value = (uuid4(), "testing")
    rows_cursor = AsyncMock()
    rows_cursor.fetchall.return_value = []
    connection.execute.side_effect = [index_cursor, identity_cursor, rows_cursor]
    assert await converted_index.indexed_outputs(connection) == ([], "available", [])
